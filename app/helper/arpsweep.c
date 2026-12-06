/*
 * arpsweep: the only program in the Scavenger image with a network privilege (cap_net_raw, as a file
 * capability). It does one thing: send ARP requests to every address of a private IPv4 network that the
 * given interface is directly on, and print the replies. See docs/THREAT-MODEL.md §3.
 *
 * Usage:   arpsweep <interface> <network/prefix> <packets-per-second> <wait-ms>
 * Output:  one line per reply: "<ipv4> <mac>"
 * Refuses: non-private networks, prefixes shorter than /16 or longer than /30, networks the interface is not
 *          on, rates outside 1..1000 pps, waits outside 100..10000 ms.
 *
 * SPDX-License-Identifier: AGPL-3.0-only
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <net/ethernet.h>
#include <net/if.h>
#include <netinet/if_ether.h>
#include <netpacket/packet.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define MAX_SEEN 65536

static int fail(const char *msg) {
    fprintf(stderr, "arpsweep: %s\n", msg);
    return 2;
}

static int is_private(uint32_t a) { /* host byte order */
    return (a >> 24) == 10 || (a >> 20) == 0xAC1 /* 172.16/12 */ || (a >> 16) == 0xC0A8 /* 192.168/16 */;
}

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

static long parse_long(const char *s, long lo, long hi, int *ok) {
    char *end;
    errno = 0;
    long v = strtol(s, &end, 10);
    *ok = (errno == 0 && *s && *end == '\0' && v >= lo && v <= hi);
    return v;
}

static unsigned char seen[MAX_SEEN / 8];

static void drain(int fd, uint32_t net, uint32_t size, uint32_t my_ip) {
    unsigned char buf[128];
    for (;;) {
        ssize_t n = recv(fd, buf, sizeof buf, MSG_DONTWAIT);
        if (n < 42) return;
        struct ether_arp *arp = (struct ether_arp *)(buf + sizeof(struct ether_header));
        if (ntohs(arp->ea_hdr.ar_op) != ARPOP_REPLY) continue;
        uint32_t ip;
        memcpy(&ip, arp->arp_spa, 4);
        ip = ntohl(ip);
        if (ip == my_ip || ip < net || ip >= net + size) continue; /* only answers from the swept network */
        uint32_t off = ip - net;
        if (seen[off / 8] & (1u << (off % 8))) continue;
        seen[off / 8] |= (unsigned char)(1u << (off % 8));
        struct in_addr a = {htonl(ip)};
        const unsigned char *m = arp->arp_sha;
        printf("%s %02X:%02X:%02X:%02X:%02X:%02X\n", inet_ntoa(a), m[0], m[1], m[2], m[3], m[4], m[5]);
    }
}

int main(int argc, char **argv) {
    if (argc != 5) return fail("usage: arpsweep <interface> <network/prefix> <pps> <wait-ms>");
    const char *ifname = argv[1];
    if (strlen(ifname) == 0 || strlen(ifname) >= IFNAMSIZ) return fail("bad interface name");

    char cidr[32];
    if (strlen(argv[2]) >= sizeof cidr) return fail("bad network");
    strcpy(cidr, argv[2]);
    char *slash = strchr(cidr, '/');
    if (!slash) return fail("network must be address/prefix");
    *slash = '\0';
    int ok;
    long prefix = parse_long(slash + 1, 16, 30, &ok);
    if (!ok) return fail("prefix must be between /16 and /30");
    struct in_addr addr;
    if (inet_pton(AF_INET, cidr, &addr) != 1) return fail("bad network address");
    uint32_t mask = prefix == 0 ? 0 : 0xFFFFFFFFu << (32 - prefix);
    uint32_t net = ntohl(addr.s_addr) & mask;
    uint32_t size = ~mask + 1u;
    if (!is_private(net) || !is_private(net + size - 1)) return fail("only private networks may be swept");

    long pps = parse_long(argv[3], 1, 1000, &ok);
    if (!ok) return fail("rate must be 1..1000 packets per second");
    long wait_ms = parse_long(argv[4], 100, 10000, &ok);
    if (!ok) return fail("wait must be 100..10000 ms");

    int fd = socket(AF_PACKET, SOCK_RAW, htons(ETH_P_ARP));
    if (fd < 0) return fail("cannot open raw socket (needs cap_net_raw)");

    struct ifreq ifr;
    memset(&ifr, 0, sizeof ifr);
    strncpy(ifr.ifr_name, ifname, IFNAMSIZ - 1);
    if (ioctl(fd, SIOCGIFINDEX, &ifr) < 0) return fail("no such interface");
    int ifindex = ifr.ifr_ifindex;
    if (ioctl(fd, SIOCGIFHWADDR, &ifr) < 0) return fail("cannot read interface MAC");
    unsigned char my_mac[6];
    memcpy(my_mac, ifr.ifr_hwaddr.sa_data, 6);
    ifr.ifr_addr.sa_family = AF_INET;
    if (ioctl(fd, SIOCGIFADDR, &ifr) < 0) return fail("interface has no IPv4 address");
    uint32_t my_ip = ntohl(((struct sockaddr_in *)&ifr.ifr_addr)->sin_addr.s_addr);
    if ((my_ip & mask) != net) return fail("interface is not on that network");

    struct sockaddr_ll sll;
    memset(&sll, 0, sizeof sll);
    sll.sll_family = AF_PACKET;
    sll.sll_protocol = htons(ETH_P_ARP);
    sll.sll_ifindex = ifindex;
    if (bind(fd, (struct sockaddr *)&sll, sizeof sll) < 0) return fail("cannot bind to interface");
    sll.sll_halen = ETH_ALEN;
    memset(sll.sll_addr, 0xFF, ETH_ALEN);

    unsigned char frame[42];
    struct ether_header *eh = (struct ether_header *)frame;
    struct ether_arp *arp = (struct ether_arp *)(frame + sizeof *eh);
    memset(eh->ether_dhost, 0xFF, ETH_ALEN);
    memcpy(eh->ether_shost, my_mac, ETH_ALEN);
    eh->ether_type = htons(ETHERTYPE_ARP);
    arp->ea_hdr.ar_hrd = htons(ARPHRD_ETHER);
    arp->ea_hdr.ar_pro = htons(ETHERTYPE_IP);
    arp->ea_hdr.ar_hln = ETH_ALEN;
    arp->ea_hdr.ar_pln = 4;
    arp->ea_hdr.ar_op = htons(ARPOP_REQUEST);
    memcpy(arp->arp_sha, my_mac, ETH_ALEN);
    uint32_t spa = htonl(my_ip);
    memcpy(arp->arp_spa, &spa, 4);
    memset(arp->arp_tha, 0, ETH_ALEN);

    long gap_us = 1000000L / pps;
    for (uint32_t off = 1; off + 1 < size; off++) { /* skip network and broadcast addresses */
        uint32_t ip = net + off;
        if (ip == my_ip) continue;
        uint32_t tpa = htonl(ip);
        memcpy(arp->arp_tpa, &tpa, 4);
        if (sendto(fd, frame, sizeof frame, 0, (struct sockaddr *)&sll, sizeof sll) < 0 && errno != ENOBUFS)
            return fail("send failed");
        drain(fd, net, size, my_ip);
        usleep((useconds_t)gap_us);
    }
    long end = now_ms() + wait_ms;
    struct pollfd p = {.fd = fd, .events = POLLIN};
    for (long left; (left = end - now_ms()) > 0;) {
        if (poll(&p, 1, (int)left) > 0) drain(fd, net, size, my_ip);
    }
    fflush(stdout);
    close(fd);
    return 0;
}
