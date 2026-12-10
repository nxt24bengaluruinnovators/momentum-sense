# Momentum Sense inbox (Rival Radar)

The decision inbox page: a React + Vite app that reads and writes through the inbox API in
[src/inbox_api.py](../src/inbox_api.py). It replaces the earlier vanilla-JS page in `web/`.

## Run it

```sh
npm install
npm run dev        # http://localhost:5173
```

There are two modes, chosen by whether `VITE_COGNITO_CLIENT_ID` is set in `.env.local`:

| Mode | When | Sign-in | API |
|---|---|---|---|
| Deployed | `.env.local` has the three `VITE_*` values (see [.env.example](.env.example)); `scripts/deploy_inbox.py` writes the file | Cognito username and password; the role is the account's `custom:role` | `VITE_API_BASE_URL` (API Gateway), with the Cognito token |
| Local | `npm run dev` with no `VITE_COGNITO_CLIENT_ID` | A name and a role picked on the form | `/api`, proxied by Vite to `python src/inbox_api.py --serve 8501`, with `X-Dev-Approver` / `X-Dev-Role` headers |

Local mode exists only under `npm run dev`; `npm run build` leaves it out, and a build without the
`VITE_*` values shows a configuration message instead of a sign-in form.

## Which component calls which route

| Where | Route |
|---|---|
| `fetchRadar()` in [src/services/radarApi.js](src/services/radarApi.js), called by `App.jsx` after sign-in and after every write | `GET /summary`, `GET /decisions`, `GET /decisions/{offer_id}` for each offer, `GET /log`, `GET /reference` |
| Hot Radar, All Signals (`App.jsx`) | the decisions from `fetchRadar()` |
| Our Live Ops, Playbook (`App.jsx`) | `rr_calendar` and `action_library` from `GET /reference` |
| Audit Log (`App.jsx`) | `GET /log` |
| Budget in the header | `budget_remaining_inr` from `GET /summary`, for the month of `as_of` |
| Accept / Switch / Reject in `DecisionModal.jsx` | `POST /decisions/{offer_id}/approval` |
| Sign-offs tab in `DecisionModal.jsx` | `POST /decisions/{offer_id}/signoffs/{signoff_id}` |
| Replay button in the header (Director of Marketing or above) | `POST /replay` |
| `LoginPage.jsx` | Cognito `InitiateAuth`; in local mode `GET /summary` for the role names |

The server decides who may approve, which sign-offs are open and which soft rules must be accepted; the
page mirrors those checks to disable buttons and shows the server's refusal text when one comes back (HTTP 409).

Each card's badge is the server's confidence score for the recommended play, and the Hot Radar queue is sorted
by it.

Competitor logos are in `public/assets/brands/`; the paths are set in `COMPETITOR_BRANDS` in `radarApi.js`.
Chai Sutta Bar has no logo file yet, so its initials show.

## Checks

```sh
npm run build
npm run lint
```
