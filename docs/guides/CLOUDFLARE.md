# Connect Cloudflare

Lets Scavenger show what your Cloudflare Tunnels make public. It needs an API token that can only **read** two things.
Takes about 5 minutes.

*Menus checked on 7 December 2026, up to the final Create Token button. Cloudflare changes them often, so yours may differ.*

## 1. Check how your tunnels are managed

1. Sign in at [dash.cloudflare.com](https://dash.cloudflare.com).
2. In the left sidebar, under **Protect & connect**, choose **Networking > Tunnels**.
3. Click a tunnel's name, then its **Routes** tab. If your addresses are listed as **Published application** and there's
   an **Add route** button, the tunnel is most likely managed in the dashboard, which is the simple case. Check each tunnel.

> **Careful:** the tunnel's **Overview** tab has a **Tunnel token** box. It's a secret, and it isn't the token Scavenger
> needs. Don't copy it, and don't press **Rotate token**, **Disconnect all** or **Add a replica**.

## 2. Create the token

1. Click the person icon at the top right, then **Settings**.
2. Under **User settings**, choose **API credentials > API tokens**.
3. Click **+ Create token**. This only opens the form.
4. **Token name:** `Scavenger (read-only)`
5. Under **Policies**, click **Start from scratch** (tagged Custom), then **Start with an Account policy**.
6. Next to **Include**, change **All accounts** to the account that holds your tunnels.
7. In the permission search, type `tunnel`. On the **Cloudflare Tunnel** row, tick **Read**.
8. Replace the search with `Access: Apps`. On the **Access: Apps and Policies** row, tick **Read**.
9. Leave **Token expiration** and **Client IP address filtering** as they are.
10. Click **Continue to summary**. It should show only these two permissions, both **Read**:
    - Cloudflare Tunnel
    - Access: Apps and Policies
11. Click **Create Token** and copy the token. It's shown once.

Choose Read, never Edit: Cloudflare doesn't let Scavenger check this for you.

## 3. Connect Scavenger

1. In Scavenger: account menu > **Cloudflare connection**. Paste the token and press **Connect**.
   If Scavenger asks for your **Account ID**, copy the whole address of any page in your Cloudflare dashboard and paste it.
2. For each tunnel, choose which machine runs it.

## Where people get stuck

- **Two kinds of token.** Use **API tokens** under **User settings**, not **Account API tokens** further down.
- **Two create buttons.** **+ Create token** opens the form; **Create Token** on the summary page creates it.
- **Similar names.** **Access: Apps** isn't the same as **Access: Apps and Policies**.
- **Extra tick boxes.** Leave **Edit** and **Revoke** unticked.
- **Ticks seem to vanish.** A new search hides permissions you've ticked, but they stay selected.
- **Tunnels set up in a file.** Cloudflare doesn't label these clearly. If Scavenger says you have one, add **Zone: Read**
  and **DNS: Read** for your domains. (Not tested yet.)

## To disconnect

Press **Disconnect and forget the token** in Scavenger, then delete the token in Cloudflare on the same API tokens page.
