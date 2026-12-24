# Sending to other services

Connectors send things from Grimoire to another service, such as a virtual
tabletop: a map with its walls, doors and lights, a token, a track, a wiki page as
a handout, or a character. Each service is a **connector add-on**, installed like
any other [add-on](addons.md). The first is for [CozyVTT](#cozyvtt).

Each person connects with a key from their own account on the service, so what
they send lands in their account there, with their permissions. A person can
have a key for this server's own copy of the service and for any servers of
their own - a friend's virtual tabletop, or one they run - and picks which one
each time they send.

## Setting one up

1. **An admin installs the connector** under Settings → Add-ons → Connectors.
2. **An admin sets the server's address for it** (optional) under Settings →
   Add-ons → Other services. This address may be on your local network or a
   Docker network, such as `http://cozyvtt-backend:4000`. When people cannot open
   that address in their browser, also give the one they can, such as
   `https://vtt.example.com`: links to what was sent, and to where a key is made,
   use it, while requests still go to the first. Pin both instead with
   [`CONNECTOR_ADDRESSES`](configuration.md), which makes them read-only in Settings:

   ```yaml
   environment:
     CONNECTOR_ADDRESSES: '{"cozyvtt": {"address": "http://cozyvtt-backend:4000", "public_address": "https://vtt.example.com"}}'
   ```

   An entry may also be just the address, as in `{"cozyvtt": "http://cozyvtt-backend:4000"}`.

   The admin also decides whether people may **use a different server** of the
   service, such as one they run themselves. That is on unless turned off.
3. **Each person adds their key** under Settings → Connections → Other services:
   paste it under **This server's CozyVTT** and choose **Check and save**.
   Grimoire tries the key before saving it, so a typo or a key for another server
   is caught then. **Add a CozyVTT server** adds one of your own, with a name, its
   address (public and `https://`) and your key for it. Each saved key can be
   tested, replaced or removed, and one of your own renamed.

## Sending

- **One item:** a map, token or audio page has **Send to …** in its **⋮** menu. A
  character and a wiki page have a send button in their header.
- **A whole campaign:** the campaign's **⋮** menu has **Send to another
  service…**, which sends its maps, tokens, audio and wiki pages one after another
  with the service's default options. An item that cannot go where you picked - a
  map to a campaign you only play in - is skipped with the reason, and the rest
  still go.

Pick where it goes - which of your servers, when you have more than one, and a
campaign there, for example - and any options the service offers. Sending the same item to the same place again **updates** the earlier
copy when the connector supports it, and the dialog says which will happen.

What goes:

| Item | Sent as |
| --- | --- |
| Map | A Universal VTT file: the picture, the grid, and the walls, doors and lights drawn in the [map editor](uvtt-editor.md). A picture linked to a `.uvtt` file sends that file's geometry. PDF, video and archive maps cannot be sent |
| Token | The picture, converted when the service wants another format or a smaller file; an animated GIF that is converted becomes one still picture. Video and archived tokens cannot be sent |
| Audio | The track as it is. Grimoire never converts audio: a track in a format the service does not take is refused, naming the formats it does |
| Wiki page | Its markdown, as a handout. `\|\|GM secrets\|\|` are removed, whoever sends it and whoever they are for |
| Character | The sheet as plain sections - numbers, short lines, long texts and tables, following the sheet's layout - with its token: your token in the character's campaign, or else its portrait |

You can send what you can read in Grimoire, as you could download or export it.
Guests cannot use connectors.

Grimoire waits up to 10 minutes for the other service to take one item, and works
on up to 4 things for one person at a time.

## CozyVTT

The [CozyVTT](https://github.com/CheekyChinchilla/CozyVTT) connector needs
CozyVTT 1.8 or later, for its API keys. Before anyone can connect:

1. **A CozyVTT admin turns API keys on**, for the server (Admin → Settings) and
   for each account that will use one (Admin → Users). Admins always may.
2. **Each person makes a key** on their CozyVTT Profile page, with write access
   to **Assets, Maps, Handouts, Characters** and **Campaigns** (or **Everything**),
   and pastes it into Grimoire.

If Grimoire and CozyVTT run in one Docker Compose project, set the server's
address to CozyVTT's backend service on the shared network. Requests then never
leave the host. Set the public address too, to where people open CozyVTT, or the
"Open in CozyVTT" link after a send points at the Docker address.

What it does with each item:

- **Maps** become a map in a campaign you GM, through CozyVTT's Universal VTT
  import, with walls, doors and lights. Choose the grid size CozyVTT draws at;
  the walls line up whatever it is.
- **Tokens** go to your CozyVTT asset library, or into a campaign you play in.
- **Audio** goes to your asset library, or into a campaign you GM. CozyVTT takes
  MP3, OGG and WAV.
- **Wiki pages** become a handout in a campaign you GM. Sending a page again
  replaces the handout's text.
- **Characters** become a **Flexible** sheet, CozyVTT's sheet with no game
  system, with your token. CozyVTT adds a Flexible character only to a campaign
  with no game system set; for any other, send it without a campaign. Sending a
  character again updates its name and sheet.

## How your key is kept

- **Encrypted at rest.** The key is encrypted under a key derived from
  `SECRET_KEY` as it is saved, the same way as the OIDC client secret. A copy of
  the database or a backup, which does not hold `SECRET_KEY`, cannot use it.
  Changing `SECRET_KEY` leaves saved keys unreadable; Grimoire then asks each
  person to save theirs again.
- **Never shown again.** Settings shows only the key's last four characters. No
  part of the API returns the key.
- **Only from a signed-in session.** A key for another service can be saved from
  Settings, not with a Grimoire API key, so a leaked Grimoire key cannot point
  your sends somewhere else.
- **Only to the address it was saved for.** If an admin changes the server's
  address for a service, keys saved for the old one are not sent to the new
  one until their owners save them again. Grimoire never follows a redirect from
  the service, so it cannot be bounced elsewhere with your key.
- **Your own address must be public.** An address you enter must use `https`
  and resolve to a public address. Grimoire checks the address it actually
  connects to, so a name that resolves somewhere private later is still refused.
  Only an admin can choose an address on the local network. When Grimoire reaches
  the internet through a proxy (`HTTPS_PROXY`), the proxy looks names up instead,
  so Grimoire can refuse a private address typed as one but not a name that leads
  to one: have the proxy refuse private addresses itself.
- **Add-ons never see it.** A connector is a declarative definition with no code.
  Grimoire makes every request itself and adds the key on the way out.
- **Gone with the account.** Keys are deleted with their owner, not carried over
  when accounts are merged, and deleted for everyone when the connector is
  uninstalled.

## Writing a connector

A connector is one YAML file, `connectors/<id>/<id>.yml` in an add-on source,
with `kind: connector` and a `connector` block. It is declarative only: it may
not have a script, and Grimoire makes every request it describes.

```yaml
id: my-vtt
name: My VTT
version: 1.0.0
kind: connector
grimoire_min_version: 1.13.0
connector:
  address:                     # omit `fixed` for an address admins and users set
    label: My VTT address
    # fixed: https://api.example.com   # one public service everyone uses
  auth:
    header: X-API-Key          # the header the key goes in
    prefix: ""                 # e.g. "Bearer "
    pattern: 'myvtt_[A-Za-z0-9]{20,}'   # what a key looks like
    help: Make one on your profile page.
    help_url: /profile         # relative to the address, or absolute
  test:                        # proves a key works; `account` names its owner
    path: /api/me
    account: $.username
  error_message: $.message     # where an error response keeps its message
  targets:                     # what a user picks to send into
    campaign:
      label: Campaign
      path: /api/campaigns
      list: "$.campaigns[?(@.role == 'GM')]"
      id: "@.id"
      name: "@.name"
  sends:
    token:
      targets: { campaign: optional }
      accept:
        image: { formats: [png, webp], max_mb: 5, convert: webp }
      steps:
        - method: POST
          path: /api/campaigns/{targets.campaign}/tokens
          when: targets.campaign
          multipart: { file: '{files.image}', name: '{item.name}' }
          save: { token_id: $.id }
      remember: '{saved.token_id}'
      link: '{address}/campaigns/{targets.campaign}'
```

**Templates.** Paths, `query`, `json` and `multipart` values are templates.
`{namespace.path}` is replaced from:

| Namespace | Holds |
| --- | --- |
| `item` | The item's fields (below) |
| `files` | Its files, usable only as a whole `multipart` field |
| `targets` | The ids the user picked, by target name |
| `options` | The send's options, as the user set them |
| `saved` | Values earlier steps saved from their responses with `save` (JSONPath) |
| `remote` | `remote.id`: what `remember` kept from the last send of this item to the same place |
| `address` | The service's address |

A JSON string that is exactly one placeholder keeps the value's type - a number,
a list, a whole object - so `data: { sections: '{item.sections}' }` sends a
structure. In a path, every value is escaped as one URL segment, and an empty
one stops the send. A step with `when: <value>` runs only when that value is
present, and one with `unless:` only when it is not. Every placeholder is
checked when the add-on loads: one the item does not have, a target the send
does not list, or a `saved` value no step saves is an error then, not halfway
through a send.

**What each item provides:**

| Kind | `item` | `files` |
| --- | --- | --- |
| `map` | `name`, `description`, `grid_px`, `width_cells`, `height_cells` | `uvtt` (a Universal VTT file), `image` |
| `token` | `name` | `image` |
| `audio` | `name`, `artist`, `album`, `duration` | `audio` |
| `handout` | `name`, `markdown` (GM secrets removed), `campaign` | - |
| `character` | `name`, `status`, `system`, `sections` | `portrait`, `token` |

A character's `sections` is a list of `{id, title, type, ...}`: `stats` with
`fields: [{id, name, value}]`, `list` with `items: [{id, text, checked?}]`,
`text` with `value`, and `table` with `columns: [{id, name}]` and
`rows: [{id, cells}]`.

**Files.** `accept` says what the service takes for each file: `formats`,
`max_mb`, and for pictures `convert` (`webp`, `png` or `jpeg`), which re-encodes
and scales down a picture that does not fit. Audio is never converted.

**Options** (`boolean`, `number` with `min`/`max`, `text`, or `select` with
`choices`) appear in the send dialog with their `default`.

**Sending again.** With `remember` set, `update` steps run instead of `steps`
when the item was sent to the same place before; if the service answers `404`
(the copy is gone), the ordinary steps make a new one.
