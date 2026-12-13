# Good Home · Bay Area adoption watch

![tag:innovationlab](https://img.shields.io/badge/innovationlab-3D8BD3)
![tag:hackathon](https://img.shields.io/badge/hackathon-5F43F1)

Good Home is a Fetch.ai agent that finds real Bay Area adoption listings, remembers dogs it has recommended, and prepares editable Oakland Animal Services application drafts. It uses East Bay SPCA and the public nØkill Network MCP, with RescueGroups.org when a key is configured.

**Agent address** `agent1qwk7r0y85dhpm44jawy7mnkcf5unlgrl47vuvqfk84pc0pl47rnf7cz28dw`. [Chat with Good Home in ASI:One](https://asi1.ai/ai/agent1qwk7r0y85dhpm44jawy7mnkcf5unlgrl47vuvqfk84pc0pl47rnf7cz28dw).

## Try the workflow

In ASI:One:

1. Send `Set watch: adult dogs within 30 miles of Oakland`.
2. Send `preview` to see photographed listings, or `preview oakland` for Oakland Animal Services.
3. Send `Prepare application 1`, using the number on an Oakland listing. If you picked a dog on Oakland's website, use `Prepare Oakland application: Dog name`.
4. Answer six short questions in English or say `skip`. Review the draft and use `Edit answer 2: …` to correct it.
5. Send `Confirm application` and download the editable PDF. The link works for 15 minutes. Complete the remaining fields and follow Oakland's adoption instructions.

The draft uses the [City of Oakland's official fillable questionnaire](https://www.oaklandca.gov/files/assets/city/v/1/animal-services/documents/dog-adoption-questionnaire.pdf). It fills the dog name and answered questions and leaves personal contact information, acknowledgements and signatures blank. Good Home never files an application. `Delete application` erases the draft and revokes its download link. In-product drafts expire after 24 hours. ASI:One may retain the conversation separately.

### Local tests

Python 3.10+ is required. Install `requirements.txt` first. The local search demo needs zero API keys.

```sh
python3 demo.py
python3 -m unittest -v
```

Send these as separate messages in the local demo (or an ASI:One agent started with `GOOD_HOME_DEMO_ONLY=1`):

1. `Set watch: small adult dog, cat-friendly, within 30 miles of San Francisco`
2. `Demo next day`
3. `New matches`
4. `History`

The first search returns Miso and Pepper. The demo day then makes Olive available. The next request has zero new dogs. History includes all three.

Other commands are `Check now`, `Status`, `Update watch: ...`, and `Delete watch`. Setup accepts common English and Chinese descriptions for the supported filters. The parser recognizes Bay Area cities, approximate radius, size, age, and confirmed cat compatibility. The response echoes the interpreted criteria. Chinese command aliases include `新匹配`, `演示下一天`, and `历史`.

## Guided intake in ASI:One

Say “Find me a small adult dog.” Good Home asks for a location if needed, then asks about cat compatibility and allergy or shedding concerns only if they were not mentioned. Say `Search now` after choosing a location to skip the optional questions, or `Cancel search` to abandon the draft. A concern about allergies is kept as a note, since the source cannot verify suitability. `Set watch: …` and `Update watch: …` still allow a one-message search.

### OpenAI search interpretation (optional)

Enable V2 by setting the agent process's `OPENAI_API_KEY` or by saving a key next to its SQLite database:

```sh
python setup_openai.py --key-file /path/to/openai.key
```

Run this from your own terminal. The key is entered with echo disabled, tested with one synthetic request, then written with owner-only permissions. Use a key issued by the API organization that holds your credit. The agent reads the file when a new message arrives. Set `GOOD_HOME_OPENAI_KEY_FILE` if the file lives elsewhere, or `GOOD_HOME_OPENAI_MODEL` to override the default `gpt-5.4-mini`. For a hosted agent, store the key in the server's environment or secret manager. Keep the key outside your Git repository and client-side code.

OpenAI receives search messages for interpretation. Good Home keeps watch state and task execution in Python. The model returns structured preferences, which are validated locally, and Good Home asks about any details it still needs. The Responses API request uses `store: false`. Application answers and PDF contents are handled locally, and the rules still handle searches when the key is absent or the model call fails.

## Run the Fetch.ai agent

Agent name: **good-home-bay-area**. The runtime prints the address for the configured seed on startup.

1. Create an environment and install the SDK.

   ```sh
   python3 -m venv .venv
   . .venv/bin/activate
   python -m pip install -r requirements.txt
   ```

2. Configure `GOOD_HOME_AGENT_SEED` via the deployment host's secret store. Use a stable private random value with at least 32 characters. Keep it outside Git. Set `GOOD_HOME_DB` to a file on a persistent volume. The default is `data/good-home.sqlite3`.
3. Run `python agent.py` on a continuously running host. For the first Mailbox pairing, use the inspector URL printed at startup, sign in to Agentverse, and select **Connect → Mailbox**. If pairing through a local browser, keep the agent running during the pairing. The agent uses port 8000 by default.
4. Check the agent profile and published chat protocol in Agentverse. In the same ASI:One conversation, select the registered agent and run the four-message demo above. Confirm the agent's address and verify discovery, an actual reply, and delivery deduplication before recording the submission video.

### Enable application downloads

Run `python downloads.py --db /path/to/good-home.sqlite3 --port 8098` with the same database as the agent. Expose only the download service at an HTTPS origin and set `GOOD_HOME_PUBLIC_URL` to that origin before starting `agent.py`. Use a permanent HTTPS origin for unattended deployment. A temporary tunnel to port 8098 is enough for a supervised demo. The Agentverse profile URL stays the same when using the same private agent seed. Use that profile as the project link.

[Fetch.ai Mailbox setup](https://uagents.fetch.ai/docs/agentverse/mailbox) · [Merry Shipmas Fetch.ai hackpack](https://www.fetch.ai/events/hackathons/merry-shipmas-2026-a-christmas-hackathon-by-nerdconf-x-fetch-ai/hackpack)

## Use the live data sources

If there are no new matches, Good Home says whether matching dogs were already shown and links to local shelters. `More sources` opens those shelter directories. `Show age unverified` offers separately labeled, unseen leads with photos that still satisfy the other saved filters. It does not change the watch.

Without a key, the ASI:One agent checks [The nØkill Network read-only MCP](https://www.nokillnetwork.org/developers/mcp), which requires no account. It searches nine Bay Area locations and displays each result with the provider's original contact link. The provider's results are capped per search and not a complete Bay Area inventory. Distance is approximated using the city location. Unspecified age, size, or cat compatibility never satisfies a corresponding strict filter. Listings without an original photo are omitted. Natural requests such as “find me a dog within 30mi and not puppy” reuse the prior city if omitted and match only known adult or senior dogs. The place lookup uses U.S. Census TIGERweb incorporated and designated place coordinates. See [nØkill Network terms](https://www.nokillnetwork.org/developers/terms).

Send `Update watch: any dog within 30 miles of Oakland`, then `Status` to verify the source is The nØkill Network. Set `GOOD_HOME_DEMO_ONLY=1` before starting the agent for a deterministic, fictional demo.

### Optional RescueGroups integration

Request a public key for the actual Good Home app URL and disclose delivery of listing fields inside Fetch.ai/ASI:One chats. Good Home uses rules to match those fields and does not train models on provider data. [Public API key request](https://manage.rescuegroups.org/public_api_signup) · [API terms](https://rescuegroups.org/api-terms-of-service/).

- Local default: run `python3 setup_rescuegroups.py` and paste the key at the hidden prompt. The helper checks production before saving it privately to `data/rescuegroups.key`. If the agent uses a different database directory, pass `--key-file /path/to/rescuegroups.key` to match it. The running agent detects the file without a restart.
- Hosted: use the host's secret store for `RESCUEGROUPS_API_KEY`. An existing key in that environment variable takes precedence over the local file.
- In ASI:One, ask `Check now` and then `Status`. Live mode lists presently available listings from the current Pacific-day snapshot, with organization attribution and links when supplied. `New matches` returns up to three unseen listings with their original photos at a time. `History` shows previously matched listings that are still in the source. Deduplication uses the RescueGroups listing ID for this one source.
- Search fetches RescueGroups v5 available dogs by radius, then clips usable locations to the nine Bay Area counties. County polygons come from [U.S. Census Bureau TIGERweb](https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/1), simplified to 0.001 degrees. Location uses the provider's animal location when supplied and the organization location otherwise.
- To stop displaying an organization’s data, add its ID to the comma-separated `GOOD_HOME_EXCLUDED_ORG_IDS` setting and restart. On termination of RescueGroups access, remove the key and purge the provider’s derived listing IDs from the database and any backups. The listing details themselves are only cached in process memory until the next refresh or shutdown.

## Privacy policy

Good Home stores your Fetch.ai sender ID, the search filters it extracts (including an optional allergy concern flag), and listing IDs and dates needed for your daily watch and deduplication. We use these to fulfill your requests and keep searches separate. We do not ask for your name or address. Feed requests send predefined Bay Area postal codes and search radii to the active provider, without your sender ID or chat text. ASI:One and Agentverse transport and display the chat and its results. Their own privacy terms apply to chat data on those platforms. Say `Delete watch` to erase your Good Home watch and its match history.

## Run from ASI:Work

Open this directory as the workspace in ASI:Work. The instructions in [ASI-WORK.md](ASI-WORK.md) give the desktop app a reproducible test run that only uses local fictional data. ASI:One remains the adopter-facing interface.

## Runtime behavior

- A uAgents timer checks every minute for watches due on the Pacific calendar date. The first tick after midnight or downtime runs the pending search. It works with the chat closed while the agent process is running.
- The SQLite primary key is the sender's watch plus the stable listing ID. Matching runs and preference updates preserve previous matches. The app marks recommendations as shown after a successful chat delivery. Users request newly found dogs with `New matches`.
- In demo mode, `Demo next day` releases the next fictional batch for that watch only. The regular calendar-based job can also pick up that batch on the following day.
- The demo stores structured preferences and recommendation history keyed by the ACP sender address. Users can clear both using `Delete watch`.

## Shelter sources and on-demand checks

`Set watch: adult dogs within 30 miles of Oakland` updates the criteria and immediately returns up to six unseen photographic matches. `Check now` reads the current shelter feed again when its one-minute shared cache expires. `New matches` can return the next batch during the same day. Listing IDs remain stable across repeats.

East Bay SPCA is read from its public Oakland and Dublin adoption widget. Oakland Animal Services is a same-day, browser-verified list for the Dec 12 demo. Entries expire when that Pacific date ends. Oakland links and photos point to the original listing; automatic Oakland refresh needs an accessible feed. Oakland snapshot IDs use the original RescueGroups animal IDs so an approved RescueGroups feed can supersede them without repeating the same listing.

## In-chat digest and optional email

In ASI:One, send `preview` or `预览` to see the active search, current match count, unseen count, sources, and up to three photographed listings. It does not mark listings as seen. This is the hackathon demo flow.

For optional email delivery, create a local email preview:

```sh
python3 email_digest.py --preview good-home-preview.eml
```

For an authorized recipient, set `GOOD_HOME_DIGEST_TO`, `GOOD_HOME_DIGEST_FROM`, `GOOD_HOME_SMTP_HOST`, and any required `GOOD_HOME_SMTP_PORT`, `GOOD_HOME_SMTP_USER`, and `GOOD_HOME_SMTP_PASSWORD` in a protected environment. Set `GOOD_HOME_SMTP_MODE=ssl` for implicit TLS; the default is STARTTLS. Run:

```sh
python3 email_digest.py --send --search 'adult dogs within 30 miles of Oakland'
```

A scheduler can call the same command with a persistent `GOOD_HOME_DB`. Successful email sends mark up to ten new listings delivered for that recipient, separately from ASI:One chat. Empty searches send no email. The automated test sends to a localhost SMTP sink and checks the second run sends nothing.
