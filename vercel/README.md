# Good Home on Vercel

A public entry page for the Good Home adoption agent. The primary button opens Good Home in ASI:One, where adopters search, save a watch, and prepare a draft Oakland application.

The existing search endpoint uses East Bay SPCA's live listings and Oakland Animal Services' snapshot verified December 12, 2026. The snapshot is shown on its verification date only. The application form can still be started by entering an Oakland dog's name from its official listing. See the [City of Oakland's adoption instructions](https://www.oaklandca.gov/Community/Pets-Animals/Adopt-a-Pet/Adopt-a-Dog).

## Run locally

Install with `python -m pip install -r requirements.txt`, then run `python -m flask --app app run`. Open the URL shown in the terminal.

## Deploy

Run `vercel deploy --prod` from this directory with a signed-in Vercel account. Accept Flask auto-detection. Use the resulting production alias for the event's Live link. Verify that the home page opens without a Vercel login and that the main button points to Good Home in ASI:One.
