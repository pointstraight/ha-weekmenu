# Weekmenu online

A hosted version of Weekmenu for other households: each household makes its own week menu and
shopping list, with its own settings. It runs on Cloudflare's free plan.

- **The site** is static files. Choosing the menu and building the shopping list happen in the
  visitor's browser, by the same rules as the Weekmenu app (no AI).
- **The Worker** (`src/worker.js`) only stores and serves data in a D1 database: per household the
  settings, menus and ticked-off shopping items, and the recipe catalogue.
- **The catalogue** comes from the Weekmenu app on the Raspberry Pi, which pushes it after every
  crawl and only when something changed. Nothing about the Pi's own household is sent.
- **Sign-in** is Cloudflare Access with a one-time code by email. The Worker verifies the signed
  Access token on every request. The Pi signs in with an Access service token and may only push
  the catalogue.

Recipes are from Dagelijkse Kost (VRT). The site shows name, photo, time and ingredients and links
to the recipe on their site for the method. Keep the site invite-only.

## Set it up

You need a Cloudflare account (free plan) with Zero Trust enabled, and Weekmenu 0.6.0 or later on
the Pi. Menu names in the Cloudflare dashboard change now and then; the steps describe what to do,
not every click.

### 1. Deploy the Worker

Either connect the repository, so every push to GitHub deploys by itself:

1. Cloudflare dashboard > Workers & Pages > create an application > import a Git repository.
2. Choose `pointstraight/ha-weekmenu`, set the **root directory** to `online`, and keep
   `npx wrangler deploy` as the deploy command.

Or deploy from a computer: `cd online && npm install && npx wrangler deploy`.

The first deploy creates the D1 database `weekmenu-online` by itself; its tables are created on
the first request. Until step 2 is done the site answers "Deze site is nog niet klaar": without
Access settings the Worker refuses everything.

### 2. Put Cloudflare Access in front

1. Open the Worker > Access (under Settings) > protect this Worker behind Access. This covers the
   `workers.dev` address and any custom domain.
2. The dialog shows two values. Add both to the Worker under Settings > Variables and Secrets:
   - `TEAM_DOMAIN`, for example `https://yourteam.cloudflareaccess.com`
   - `POLICY_AUD`, the application's audience tag (several tags may be given, separated by commas)
3. In Zero Trust > Access > Applications, open the application that was created and give it a
   policy with action **Allow** that includes the email addresses of the people who may use the
   site (yours included). Make sure the login method **One-time PIN** is enabled.

### 3. Let the Pi in

1. Zero Trust > Access > Service credentials > create a **service token**. Copy the client ID and
   the client secret; the secret is shown once.
2. Add a second policy to the same application: action **Service Auth**, include that service token.
3. In Home Assistant: Settings > Apps > Weekmenu beheer > Configuration. Fill in
   - `online_url`: the address of the site, for example `https://weekmenu-online.yourname.workers.dev`
   - `online_client_id` and `online_client_secret`: the two values of the service token
4. Save, restart the app, and press **Nu publiceren** on the Status tab of Weekmenu beheer. From
   then on the app publishes by itself after each time it fetches new recipes.

### 4. Invite a household

Add their email addresses to the Allow policy (step 2.3) and send them the address. At the first
visit they answer three questions and get their first menu. On a phone they can add the site to
the home screen, where it opens like an app.

Housemates share one menu: in Instellingen > Samen gebruiken one of them invites the other, who
accepts at the next visit. The other person's address must also be in the Allow policy.

### Optional: your own address

Worker > Settings > Domains & Routes > add a custom domain such as `menu.example.be`. Use that
address as `online_url` and for the people you invite.

## What the free plan allows

A Worker on the free plan gets 10 ms of CPU time per request and 100,000 requests a day; D1 allows
5 million rows read and 100,000 rows written a day. The Worker never parses the catalogue and
pastes stored documents into its answers as they are, so a request costs a fraction of that. Static
files do not count as Worker requests.

## Develop and test

```sh
cd online
npm install
cp .dev.vars.example .dev.vars      # signs you in as a test address, on localhost only
npx wrangler dev                    # http://127.0.0.1:8787 with a local database
python3 test/dev_catalogue.py       # fills it with a made-up catalogue through the app's publish code
npm test
```

`npm test` runs three sets of tests: the Worker in a local Cloudflare runtime with real signed
tokens, the menu rules, and a comparison of the site's JavaScript with the app's Python on the
same catalogue (`test/parity_fixture.py`; needs Python 3).

The shopping and menu logic exists twice: in Python in the app (`weekmenu/app/selector.py`,
`shopping.py`) and in JavaScript here (`public/logic/`). Ingredient lines are parsed once, on the
Pi, and exported ready-made; the JavaScript only scales, merges and formats. Change the rules in
both places and let the parity test confirm they still agree.
