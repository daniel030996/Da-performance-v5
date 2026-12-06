# Privacy policy (draft)

**Draft for Daniel to review before it is published. This is not legal advice and it is not a live policy until Daniel approves the wording, adds the legal name and contact details, and publishes a URL.**

This note describes what the DA Performance backend in this repository actually does. It does not describe a future feature. The iOS app's privacy manifest (PrivacyInfo.xcprivacy) and the App Store privacy nutrition labels are separate and have to be completed on the iOS side.

## Who this applies to

The service is the HTTP API and the `/codes` page in this project. There are no user accounts, no sign-up, and no profile.

Daniel still needs to insert the legal name of the operator, a contact email, and a postal address before publication.

## What the service does

- It looks up a UK vehicle registration with the DVLA Vehicle Enquiry Service and returns the details DVLA sends (make, year of manufacture, fuel type, engine capacity, colour, and similar fields). DVLA's API does not return the model. When model is missing, the response says "Not supplied by DVLA".
- It searches a local fault-code database and returns general guidance when a message does not contain a fault code.
- It serves the fault-code HTML page.

## Registration numbers

A registration is typed in the app and sent to this backend as the JSON body of `POST /api/vehicle`. This backend then sends that registration to DVLA:

`https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles`

DVLA's own API guide treats the registration as sensitive information and requires it in the POST body rather than in the URL, because the Information Commissioner's Office treats a vehicle registration number as personal data.

This backend:

- does not write the registration to its database
- does not write the registration, the DVLA API key, or the DVLA response body to its application log
- does not keep a copy after the response is sent back to the app

The response echoes the normalised registration so the app can show the vehicle it asked about. That value lives in the response, not in a store on the server.

Use of the lookup is subject to the DVLA Vehicle Enquiry Service terms that apply to the API key. Those terms are on the DVLA API Developer Portal (https://developer-portal.driver-vehicle-licensing.api.gov.uk/). Daniel should link the exact terms he accepted when the key was issued, and should keep using the API within DVLA's rate limits and acceptable-use rules. DVLA is a separate controller for the enquiry it receives.

## Logging

Application logs for a failed lookup record a status code and the fact that the call failed. They do not record the registration or the DVLA body.

The process also keeps, in memory only, the caller IP address and the time of recent vehicle lookups, so it can refuse a burst of lookups (`VEHICLE_RATE_LIMIT` per `VEHICLE_RATE_WINDOW_SECONDS`, 30 per hour by default). Those addresses are not written to disk. They are dropped when the time window passes and when the process stops.

The host (for example Render) may keep its own access log of the request path, time, status and IP address. Vehicle lookup is a POST, and the registration is not part of the URL, so that path does not contain the registration. Fault-code search uses a query string (`/api/codes?q=P0420`), so a platform access log can contain the code or keyword that was searched. It does not contain an account id, because there are no accounts.

## Other data

- Fault-code queries are not tied to a person.
- There are no cookies, no advertising identifiers, and no analytics SDK in this backend.
- If `VEHICLE_APP_TOKEN` is set, the app sends one shared secret. That secret identifies the app, not a person. It is not a user account.
- The fault-code database is public reference data with the attributions in `DATA_SOURCES.md`. It is not personal data.

## Who else receives data

- **DVLA**, when a registration is looked up, under the Vehicle Enquiry Service terms.
- **The hosting provider**, which runs the process and may store operational logs as above.

Data is not sold.

## How long it is kept

Registrations are not kept by this application. In-memory rate-limit records last only for the configured window. How long the host keeps access logs is the host's setting; Daniel should set that and mention it here before publication.

## App Store

Publishing this text at a public URL is required for review if the app is distributed with a privacy policy link. Daniel needs to:

1. Review and correct this draft, including the operator's legal name and contact details.
2. Publish it at a stable HTTPS URL.
3. Put that URL in App Store Connect.
4. Fill in the iOS privacy manifest and the App Store privacy labels so they match this behaviour (registration sent to DVLA, not stored by the app's backend, no accounts, no tracking).

This draft does not do those steps.
