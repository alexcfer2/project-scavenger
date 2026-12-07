/*
 * pinger: sends a few pings (ICMP echo requests) to one private IPv4 address and prints how long each took.
 * With arpsweep, one of the two programs in the Scavenger image with a network privilege (cap_net_raw, as a file
 * capability). See docs/THREAT-MODEL.md §3.
 *
 * Usage:   pinger <ipv4> <count> <gap-ms>
 * Output:  one line per ping: milliseconds, or "lost"
 * Refuses: addresses that aren't private, more than 5 pings, gaps outside 200..2000 ms.
 *
 * SPDX-License-Identifier: AGPL-3.0-only
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/ip.h>
#include <netinet/ip_icmp.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/random.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#define SECRET 16

struct packet {
    struct icmphdr head;
    unsigned char secret[SECRET]; /* only a reply to our own ping carries it back */
};

static int fail(const char *msg) {
    fprintf(stderr, "pinger: %s\n", msg);
    return 2;
}

static int is_private(uint32_t a) { /* host byte order */
    return (a >> 24) == 10 || (a >> 20) == 0xAC1 /* 172.16/12 */ || (a >> 16) == 0xC0A8 /* 192.168/16 */;
}

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

static long parse_long(const char *s, long lo, long hi, int *ok) {
    char *end;
    errno = 0;
    long v = strtol(s, &end, 10);
    *ok = (errno == 0 && *s && *end == '\0' && v >= lo && v <= hi);
    return v;
}

static uint16_t checksum(const void *data, size_t len) {
    const unsigned char *p = data;
    uint32_t sum = 0;
    for (size_t i = 0; i + 1 < len; i += 2) sum += (uint32_t)p[i] << 8 | p[i + 1];
    while (sum >> 16) sum = (sum & 0xFFFF) + (sum >> 16);
    return htons((uint16_t)~sum);
}

int main(int argc, char **argv) {
    if (argc != 4) return fail("usage: pinger <ipv4> <count> <gap-ms>");
    struct sockaddr_in to;
    memset(&to, 0, sizeof to);
    to.sin_family = AF_INET;
    if (inet_pton(AF_INET, argv[1], &to.sin_addr) != 1) return fail("bad address");
    if (!is_private(ntohl(to.sin_addr.s_addr))) return fail("only private addresses may be pinged");
    int ok;
    long count = parse_long(argv[2], 1, 5, &ok);
    if (!ok) return fail("count must be 1..5");
    long gap = parse_long(argv[3], 200, 2000, &ok);
    if (!ok) return fail("gap must be 200..2000 ms");

    int fd = socket(AF_INET, SOCK_RAW, IPPROTO_ICMP);
    if (fd < 0) return fail("cannot open raw socket (needs cap_net_raw)");
    if (connect(fd, (struct sockaddr *)&to, sizeof to) < 0) return fail("no route"); /* only hear from that address */

    for (long i = 0; i < count; i++) {
        struct packet out;
        memset(&out, 0, sizeof out);
        out.head.type = ICMP_ECHO;
        out.head.un.echo.id = htons((uint16_t)getpid());
        out.head.un.echo.sequence = htons((uint16_t)(i + 1));
        if (getrandom(out.secret, SECRET, 0) != SECRET) return fail("no randomness");
        out.head.checksum = checksum(&out, sizeof out);

        double sent = now_ms(), took = -1;
        if (send(fd, &out, sizeof out, 0) == (ssize_t)sizeof out) {
            struct pollfd p = {.fd = fd, .events = POLLIN};
            for (double left; took < 0 && (left = sent + 1000.0 - now_ms()) > 0;) {
                if (poll(&p, 1, (int)left + 1) <= 0) break;
                unsigned char in[256];
                ssize_t n = recv(fd, in, sizeof in, MSG_DONTWAIT);
                if (n < (ssize_t)sizeof(struct iphdr)) {
                    if (n < 0 && errno != EAGAIN && errno != EINTR) break; /* e.g. unreachable */
                    continue;
                }
                size_t skip = (size_t)(in[0] & 0x0F) * 4;
                if (skip < sizeof(struct iphdr) || (size_t)n < skip + sizeof(struct packet)) continue;
                struct packet got;
                memcpy(&got, in + skip, sizeof got);
                if (got.head.type == ICMP_ECHOREPLY && memcmp(got.secret, out.secret, SECRET) == 0) took = now_ms() - sent;
            }
        }
        if (took >= 0) printf("%.2f\n", took);
        else printf("lost\n");
        if (i + 1 < count) usleep((useconds_t)gap * 1000);
    }
    close(fd);
    return 0;
}
