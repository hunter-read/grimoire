# OpenID Connect

Grimoire authenticates against any OpenID Connect-compliant identity provider - Keycloak,
Authentik, Authelia, Auth0, Okta, and others - so you can delegate sign-in to your existing
IdP and optionally auto-create accounts.

---

## Configure

Open **Settings → Sign-in** as an admin:

1. Tick **Enable OpenID Connect**. The fields below only appear once it is on; the login page shows the button once the rest is filled in.
2. Set the **Issuer URL** (e.g. `https://idp.example.com/realms/main`) and click **Autopopulate** - the server fetches the IdP's `.well-known/openid-configuration` and fills in the endpoint URLs. You can also paste the full discovery document URL directly (e.g. `https://idp.example.com/realms/main/.well-known/openid-configuration`).
3. Paste the **Client ID** and **Client Secret** issued by your IdP. The secret is stored encrypted under `SECRET_KEY` (see [Security](security.md#feed-and-share-tokens-at-rest)); setting `OIDC_CLIENT_SECRET` in the environment instead keeps it out of the database entirely and is recommended.
4. Register the displayed **Redirect URI** with your IdP. The path is fixed - set `BASE_URL` so the host portion reflects your public origin:
   ```
   https://<your.server.com>/api/auth/openid/callback
   ```
5. (Optional) Configure:
 - **Token Issuer** - the exact `iss` value your IdP puts in tokens. Leave blank to auto-detect from the discovery document. Set this explicitly if auto-detection fails or if your IdP's issuer differs from the Issuer URL (e.g. Authentik application providers). Can also be set via `OIDC_TOKEN_ISSUER`.
 - **Groups Claim** - name of the OIDC claim that contains the user's groups. When set, roles are assigned from the **Admin group**, **GM group** and **Player group** - by default groups named `admin`, `gm` and `player`. Highest level wins; users without any matching group are denied access. The role is synced from the groups on every sign-in.
 - **Admin group / GM group / Player group** - the group that grants each role, if your provider names them differently (e.g. `grimoire-admin`). A group counts only when its name matches exactly, ignoring case; Keycloak's full-path form of a top-level group (`/grimoire-admin`) also counts, but a subgroup such as `/media/grimoire-admin` does not. A group that merely ends in a role name - `jellyfin-admin`, `media-player` - grants nothing. Leave a field blank for the default. Can also be pinned with `OIDC_ADMIN_GROUP`, `OIDC_GM_GROUP` and `OIDC_PLAYER_GROUP`.
 - **Advanced Permissions Claim** - name of the OIDC claim containing a permissions object. Supports `{viewNSFW: bool, campaignAccess: bool, apiKeys: bool}`. A missing `viewNSFW` key gives a newly registered account `false` and leaves an existing account's setting as it is; `viewNSFW: false` locks explicit content off so the user can't turn it on from their own settings (`true` leaves the choice with them); a missing `campaignAccess` key leaves [campaign access](campaigns.md#per-user-campaign-access) enabled; a missing `apiKeys` key leaves [API key access](api.md#api-keys) as it is (off unless an admin turned it on). If the entire claim is missing, access is denied - to admins too, so make sure the provider sends the claim for them as well.
 - **Match Existing Users By** - link an existing local account to the OIDC subject by email or username on first login. Subsequent logins always match by the stable subject claim, together with the provider's issuer (`iss`). Only an account not linked to a provider yet is linked this way, and campaign guest accounts never are. See [Changing provider](#changing-provider) for what happens when the issuer changes.
   - **Email:** the provider's `email` claim is matched against the account's email. A provider that reports `email_verified: false` is not matched. The address and its `email_verified` flag are read together from the ID token, or from userinfo when the ID token has no email - never one from each - and userinfo is ignored when its `sub` isn't the ID token's. While this mode is on, users can't change their own email in Settings; an admin sets it, so the address keeps identifying the right person.
   - **Username:** the provider's `preferred_username` claim is matched against the Grimoire username, ignoring case. Display names (`name`, `nickname`) are only used to name a newly registered account, never to match one. Admin accounts are never matched by username; link an admin by email, or let them keep signing in with their password. Only use this mode with a provider where users cannot choose or change their own username (self-registration off, usernames set by an administrator) - otherwise anyone can register the name of an existing Grimoire account and be signed in as it.
 - **Auto-launch** - automatically redirect to the IdP when visiting `/login`. Append `?autoLaunch=0` to bypass.
 - **Auto-register** - automatically create local accounts on first OIDC login. The new account is named after the first of `preferred_username`, `nickname`, `name` and the part of `email` before the `@` that makes a valid username (2 to 100 characters, no control characters or invisible ones such as a zero-width space), or `oidc-` and the start of the subject if none does. If another account already has that name, ignoring case, the first of these that is free is used instead, each a hyphen and something from the subject added to the name: the first 6 characters of the subject (`ada-auth0|`), the first 8 characters of a hash of the whole subject (`ada-3f9c21ab`), the first 16 characters of that hash, then those 8 characters and a number counting up from 2 (`ada-3f9c21ab-2`). The hash keeps two people apart when the provider starts every subject alike, as Auth0 does. A long name is shortened to make room. If two first sign-ins happen at once and both pick the same free name, the second is tried again and, failing that, sent back to the login page to sign in again.

Any field can also be pinned via an environment variable (see the table above). Pinned fields are shown read-only in the admin UI.

A sign-in has to finish in the browser that started it, within 10 minutes: `/api/auth/openid/login` sets a short-lived cookie that the callback must bring back. If the provider returns someone to Grimoire in a different browser or app, they see "sign-in was started in another browser" and start again from the login page there. When an app asked for the sign-in, the login page names the address to connect the app to instead, and the app itself is not told.

## Changing provider

Grimoire links an account to the provider's subject (`sub`) together with its issuer (`iss`), as a subject is only unique within one issuer. A sign-in whose subject is linked to an account through a different issuer does not sign in to that account on the subject alone. That happens after switching to another provider, and also when the same provider's issuer changes: a new hostname, `http://` to `https://`, Keycloak dropping `/auth`, or Microsoft Entra ID's v1 to v2 endpoints. Grimoire can't tell those apart, so each counts as a provider change.

Such a sign-in then goes through **Match Existing Users By**. If the email or username names the account the subject was linked to, or one not linked to any provider, that account is linked through the new issuer (an account it moves off loses its old link). Otherwise - nothing matches, or the match is an account linked to a subject of its own - the sign-in is refused with a message that an administrator needs to keep or forget the old sign-in links. No new account is made for it, even with **Auto-register** on, so nobody is handed an empty account in place of theirs.

The same goes for someone the new provider knows by a subject Grimoire has never seen, as after a switch to a different provider: if the email or username names an account still linked through the old issuer, the sign-in is refused and the account keeps its link. Only the two actions below open linked accounts to a new issuer.

Under **Settings → Sign-in → Behaviour**, an admin picks one of two actions. Both act on the issuer configured now - the **Token Issuer** if set, otherwise the one the provider's discovery document gives - and fail with an error when it can't be found:

- **Keep sign-in links** - the same provider at a new issuer URL. Save the new URL (and Token Issuer, if you set one) first, then press it before people sign in: every linked account is recorded as linked through the new issuer and signs in as before. Pressed before the new settings are saved, it records the old issuer again and changes nothing.
- **Forget links from other providers** - a genuinely different provider. Clears the link of every account linked through any other issuer, so those accounts are matched by email or username, or registered, afresh, and a subject the new provider reuses can't reach someone else's account. Turn on **Match Existing Users By** first if people should keep their accounts; otherwise they get new ones, or none without **Auto-register**. Don't use **Keep** here: a subject at the new provider may belong to a different person.

**Upgrading:** links made before this release have no issuer recorded. The first OIDC sign-in after the upgrade records its issuer on all of them, so they count as the current provider's. Let someone sign in once after upgrading, before you change provider.

## Style the sign-in button

Many providers ask apps to use their standard "Sign in with …" button, and a familiar button
is reassuring on a login page your users have never seen before. Grimoire doesn't ship any
provider's buttons or logos. Instead you style the one OIDC button yourself, so any provider can
be matched without Grimoire having to know about it.

Under **Settings → Sign-in → Button Appearance**:

- **Button text** - what the button says, e.g. "Sign in with Acme SSO". Empty uses the default.
- **Background / Text / Border Color** - CSS hex values (`#rgb`, `#rgba`, `#rrggbb` or
  `#rrggbbaa`). Leave a field empty to keep the theme's look.
- **Corner Radius** - 0 to 40 px. Empty keeps the default (8).
- **Icon** - upload the provider's logo (PNG, JPEG, WebP, GIF or SVG, up to 1 MB). It is drawn at
  20 px to the left of the button text.

A live preview shows the result as you type.

Each of these can be pinned by an environment variable, like every other OIDC field:
`OIDC_BUTTON_TEXT`, `OIDC_BUTTON_BG_COLOR`, `OIDC_BUTTON_TEXT_COLOR`, `OIDC_BUTTON_BORDER_COLOR`,
`OIDC_BUTTON_RADIUS`, and `OIDC_BUTTON_ICON` - a path to an image file inside the container (mount
it in read-only). An env value that isn't a valid color or radius is ignored with a warning in
the log. An empty `OIDC_BUTTON_ICON` pins "no icon".

### Examples

Take the logo and colors from the provider's own brand page, because those change over time and
staying within a provider's branding rules is up to you.

| Look | Background | Text | Border | Radius | Logo |
| --- | --- | --- | --- | --- | --- |
| Google, dark | `#131314` | `#E3E3E3` | `#8E918F` | `4` or `20` (pill) | the "G" from [Google's branding guidelines](https://developers.google.com/identity/branding-guidelines) |
| Google, light | `#FFFFFF` | `#1F1F1F` | `#747775` | `4` or `20` (pill) | as above |
| Discord | `#5865F2` | `#FFFFFF` | `#5865F2` | `8` | the white Clyde mark from [Discord's branding page](https://discord.com/branding) |
| GitHub | `#24292F` | `#FFFFFF` | `#24292F` | `6` | the white Invertocat from [GitHub's logos page](https://github.com/logos) |

Google's guidelines also call for Google Sans Medium at 14 px. Grimoire keeps the button in the
app's own font, so the result is a close match rather than an exact one.

GitHub and Discord sign-in is plain OAuth 2.0, not OpenID Connect, so Grimoire can't talk to
them directly. Put a broker such as Authentik or Keycloak in front of them and point Grimoire at
the broker. If the broker sends everyone straight on to one upstream provider, style the button
for that provider.

### How the icon is handled

The login page is public, so an uploaded icon is never served the way it was uploaded. Raster
images are decoded and re-encoded, and SVGs are rendered to pixels (no script runs, and external
references are ignored). Either way the result is stored as a PNG no larger than 192 px, in
`DATA_PATH/branding/`, and served from `/api/auth/openid/button-icon` with `nosniff` and a
`default-src 'none'` content security policy. That keeps an SVG from becoming a stored-XSS
payload. Colors and the radius are checked against a strict format on save, and again when the
page renders, so no setting can inject arbitrary CSS.

## Desktop and mobile apps

The Grimoire desktop and mobile apps can sign in through your provider too. The app opens your
server's normal sign-in in the device's browser, you sign in there as usual, and Grimoire asks
whether to sign the app in as you. Choose **Sign in** and the browser hands the app a one-time code
that it trades for a session. The provider still sends the browser back to Grimoire's usual callback
URL, so **there is no extra redirect URI to register**.

Connect the app to the same address you open Grimoire at in a browser (`BASE_URL`). Signing in
starts and ends there, and a sign-in that changes address on the way is refused.

It works as soon as OpenID Connect does. To allow it only in a browser, set:

```yaml
environment:
  - OIDC_APP_SIGN_IN=false
```

The code is only ever sent to `grimoire://oauth`, which opens the mobile app, or to `127.0.0.1` -
the same computer - where the desktop app is waiting for it. It works once, for 60 seconds, and only
together with a secret the app kept to itself (PKCE), so another program that catches it can't sign
in with it.

Grimoire can't tell its own apps from another program that starts a sign-in of its own, and your
provider may answer without asking anything if you are already signed in there. That is why Grimoire
always asks, for up to 5 minutes and only in the browser that signed in. **If the question appears
when you didn't just choose to sign in from the app, or appears twice, choose Cancel.** The endpoints are in the
[API reference](api.md#auth).

## Notes

- First-run setup always uses username + password. The OIDC button only appears after the IdP is fully configured.
- **Password Authentication** in **Settings → Sign-in** can only be turned off once OpenID Connect is configured, and OpenID Connect can't be turned off while password sign-in is off - so there is always a way in. `ALLOW_PASSWORD_AUTHENTICATION` pins it regardless.
- Logging out via the in-app menu suppresses the next auto-launch (so you don't bounce straight back to the IdP).
- **Back to the page you opened.** A link opened while signed out - a book, a campaign page - opens once the provider sends you back, for the button and auto-launch alike. A sign-in started from the home page, the login page or a guest invite goes to the home page. Grimoire only ever returns to a page on itself, never another site.
- The login button text is configurable per deployment (e.g. "Sign in with Acme SSO"), and so is its look - see [Style the sign-in button](#style-the-sign-in-button).
- **A provider answering with something other than JSON** - an HTML error page from a proxy in front of it, say - fails the sign-in with a message on the login page ("token exchange failed", or "the sign-in could not be verified" when it's the signing keys), and the server log says which response it was. Without a working discovery document and no endpoints filled in, the login page shows "authorization endpoint not configured".
- **Multiple replicas:** when `VALKEY_URL` is set, the short-lived login state and the cached IdP signing keys (JWKS) are shared through Valkey, so a callback can be handled by any worker or replica. Without it both are kept in process memory - fine for a single instance, but if you scale out without Valkey a login can land on a worker that never saw the flow start and fail with "invalid or expired login state". The question an app's sign-in ends with and its one-time code are shared the same way, and fail there with "This sign-in request isn't available" and "This sign-in has expired - please try again".

---

## See also

- [FAQ: configuring OIDC with Authentik](faq.md#how-do-i-configure-oidc-with-authentik) - a worked example
- [FAQ: configuring OIDC with Google](faq.md#how-do-i-configure-oidc-with-google) - another
- [Configuration](configuration.md) - pinning any OIDC field by environment variable
- [Users and permissions](users-and-permissions.md) - what each role can do
