# PG Room Rental Finder

A Django platform for customers to discover monthly PG and room listings in Maharashtra, and for verified owners to manage listings and bookings.

## Current functionality

- Customer-only public registration, email/password login, email verification gates and role-based dashboards
- Admin-only Owner account creation with pending verification before listing access
- One environment-provisioned Admin account; Admin credentials are never stored in source
- Property listing, image uploads, moderation, search, filters and pagination
- Monthly bookings, paid extensions, availability updates and the configured cancellation refund policy
- Separate monthly rent invoices with due dates, offline payment confirmation by Owners, reminders and Customer/Owner/Admin dashboards
- Razorpay Checkout orders, server-side signature/capture verification, refund requests and signed idempotent webhooks
- Configurable premium plans, verified-payment activation and an expiry/downgrade management command
- Customer favourites, property reviews, notifications and basic messaging
- Token-authenticated REST API with an OpenAPI schema and Swagger UI
- Optional Cloudinary media storage and Google Maps location selection/discovery
- About, Contact, Terms, Privacy and Cancellation Policy pages
- Environment-based database, email, map, payment, media and production settings

## Local setup

1. Create and activate a Python virtual environment.
2. Install dependencies:

   ```powershell
   pip install -r requirements.txt
   ```

3. Optionally copy `.env.example` to `.env` for local settings. Django loads `.env` automatically, and if `SECRET_KEY` is missing while `DEBUG=True`, it generates and saves a cryptographically random development key there. `.env` is ignored by Git. Local settings default to `DEBUG=True` and SQLite when no production configuration is supplied. Production must explicitly set `DEBUG=False`, a `SECRET_KEY`, a managed PostgreSQL `DATABASE_URL`, and real allowed hosts.
4. Apply migrations:

   ```powershell
   python manage.py migrate
   ```

5. Back up the database, safely inventory existing records and media, and apply only unambiguous property-name photo matches:

   ```powershell
   python manage.py setup_pg_platform
   ```

   The command writes a timestamped database backup to `backups/` before making database changes and refreshes the ID-only legacy property reconciliation report when legacy tables are present. It never creates or deletes accounts, properties, bookings, payments, or reviews; changes credentials or roles; fabricates listing details; or approves a property. Ambiguous media and missing or unverifiable data are reported for review. Use `--dry-run` to inspect without backing up or writing anything.

6. Create an administrator and start the local server:

   ```powershell
   $env:PLATFORM_ADMIN_USERNAME = Read-Host "Admin username"
   $env:PLATFORM_ADMIN_EMAIL = Read-Host "Admin email"
   $securePassword = Read-Host "Admin password" -AsSecureString
   $env:PLATFORM_ADMIN_PASSWORD = [System.Net.NetworkCredential]::new("", $securePassword).Password
   python manage.py provision_platform_admin
   Remove-Item Env:PLATFORM_ADMIN_PASSWORD
   python manage.py runserver
   ```

   For production, provide these values through the hosting provider's secret environment configuration. Do not commit credentials. The command creates only one Admin and does not reset an existing Admin's password when rerun.

## Authentication and account provisioning

The public registration page and API registration endpoint create Customers only. The website Login page accepts an email address and password and sends successful logins to the appropriate Customer, Owner, or Admin dashboard. The API continues to accept its existing username/email login identifier for compatibility.

Owner accounts cannot be registered publicly. Admin creates the single Owner account from **Admin Dashboard → Create Owner account** and supplies the Owner's login credentials securely. Owner identity and business details are recorded with the account, and property-listing access remains disabled until Admin verification.

The fixed Admin is provisioned only with `PLATFORM_ADMIN_USERNAME`, `PLATFORM_ADMIN_EMAIL`, and `PLATFORM_ADMIN_PASSWORD` set in the environment, then `python manage.py provision_platform_admin` run explicitly. No Admin registration page exists.

## Production configuration

Set `DEBUG=False`, `SECRET_KEY`, `ALLOWED_HOSTS`, and a PostgreSQL `DATABASE_URL` in the deployment environment. The application refuses production startup when `DEBUG` is false and the secret, hosts, or PostgreSQL URL are missing; it never generates a production secret. Configure an email service and third-party credentials before enabling the related integrations. `.env` is ignored by Git; do not commit credentials.

### Razorpay sandbox and refunds

1. Use Razorpay **Test Mode** credentials in `RAZORPAY_KEY_ID` (`rzp_test_...`) and `RAZORPAY_KEY_SECRET`. `RAZORPAY_LIVE_PAYMENTS_ENABLED` defaults to `False`; live-prefixed keys are rejected until the sandbox flow has been tested and the operator explicitly enables live payments.
2. Set `BOOKING_TOKEN_AMOUNT` to a positive decimal amount for a platform-wide token override, or configure the token amount on each listing. If unset or zero, the listing amount is used.
3. Configure `RAZORPAY_WEBHOOK_SECRET` to the webhook secret configured in Razorpay. Register `https://<your-domain>/payments/webhooks/razorpay/` and subscribe to `payment.captured`, `payment.failed`, `refund.processed`, and `refund.failed`. The endpoint checks `X-Razorpay-Signature` and `X-Razorpay-Event-Id`; retries of processed event IDs are idempotent.
4. Customer cancellation invokes the configured Razorpay refund policy. Staff can also create a full or partial refund from the booking administration flow and retry only a confirmed failed refund. Uncertain gateway outcomes are retained for reconciliation instead of blindly resubmitted.
5. Schedule `python manage.py reconcile_razorpay_payments` every few minutes. It fetches payment records for stale pending Razorpay orders and applies only gateway-confirmed captured or failed states. Use `--older-than-minutes` and `--batch-size` to tune each run.

The application does not include credentials and this development environment has not completed a real Razorpay sandbox transaction or refund. Never use live credentials until sandbox orders, captures, failures, refunds, reconciliation, and webhook retries have been validated separately.

### Monthly rent invoices

After the booking token is verified, the platform creates one rent invoice per booked rental month. The token is a separate, operator-configured booking charge and is never deducted from rent. Set `BOOKING_TOKEN_AMOUNT` (or the listing token amount) to a small amount relative to monthly rent. Remaining monthly rent is paid offline to the Owner at the property; the Owner records receipt with an optional reference and notes. New online rent-invoice orders are disabled in both the web and API flows. Legacy pending orders are still reconciled, and any captured after an offline confirmation is automatically sent for a Razorpay refund. A paid extension already collects the full rent for its selected next period(s), so the platform does not create duplicate monthly invoices for those prepaid extension periods. Customers, Owners and Admins have role-scoped invoice dashboards; `/api/rent-invoices/` exposes the same access-scoped records.

The `send_rent_reminders` management command sends idempotent daily email reminders to verified customer email addresses, for invoices due within three days and overdue invoices. Schedule it daily. It records attempts and reports missing provider configuration instead of silently claiming delivery. SMTP credentials are required for real reminders.

Invoices are generated for new verified bookings and paid extensions. Existing historical bookings are not automatically billed during deployment because their past offline rent may already have been paid. Reconcile any such bookings with the relevant Owner before enabling invoices for them. Cancelling a booking voids unpaid rent invoices; the existing cancellation percentages continue to apply to the booking token only. Paid-rent adjustments require Owner/support reconciliation and are not automated.

### Cloudinary media

Set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET`. Property photos use local media storage by default; Cloudinary configuration does not change profile photos or owner verification documents. For a production cutover, configure the credentials while `USE_CLOUDINARY_STORAGE=False`, back up the database and media, run `python manage.py migrate_property_media_to_cloudinary --dry-run` and then the command without `--dry-run`, and only then enable `USE_CLOUDINARY_STORAGE=True` consistently across web instances. The command keeps local originals and migrates active and legacy property-photo references. If the Cloudinary flag is enabled without credentials in development, uploads continue locally and the listing form displays a configuration warning. Cloudinary has not been configured or uploaded to in this environment.

Existing room-photo assets are inventoried in [docs/property-media-inventory.md](docs/property-media-inventory.md). `setup_pg_platform` scans all media subfolders, validates file signatures as well as extensions, excludes tiny placeholders, and only assigns photos when the full meaningful property name matches a unique listing. Other valid photos are left untouched and reported with the reason they were not matched. In Django Admin, open **Properties → Assign existing photos** to review and assign ambiguous images. Both workflows prevent reassigning the same source file or image content, copy into the configured property-image storage, and preserve the original. Listings support up to ten photos; home/search cards show the cover and a scrollable strip of all assigned photos, while property details provide the full gallery. Public pages use approved customer-review aggregates and real booking availability; only approved, available properties are public. Listings with no image show the neutral photo-unavailable fallback. District is captured when verified and remains blank when it cannot be established from existing records.

### Google Maps

Set `GOOGLE_MAPS_API_KEY` to a browser key restricted by HTTP referrer and the required Maps JavaScript API settings. It is intentionally public to the browser and must not be treated as a private server secret. Missing keys leave text/location search available and omit interactive maps.

### Email verification and SMTP

New Customer registrations and Admin-created Owner accounts receive a cryptographically generated six-digit email code. Only a keyed SHA-256 digest is stored; codes expire after five minutes, are single-use, and are limited to five incorrect attempts. Resends invalidate earlier codes, have a 60-second cooldown and allow up to five resends per hour (six deliveries including the initial code). Unverified Customers and Owners can access their verification page, profile and resend controls, but not their dashboards or protected customer/listing actions. Owner listings also remain unavailable until the separate Admin approval is complete. Admin accounts bypass registration email verification. Existing verified accounts remain verified. The OTP migration removes any outstanding email-link digests; old links must be replaced with a newly requested code.

Every password login requires a separate fresh email OTP, including Customer, Owner, Admin, superuser, Django Admin, and API logins. The login code uses a separate hashed state from registration verification, expires after five minutes, permits five incorrect attempts, and is single-use. Login-code resends have a 60-second cooldown; up to five additional codes can be delivered per account per hour (six including the first code). A correct password alone does not create a web session or API token. Email-delivery failure leaves the login unauthenticated. Normal navigation after a successful OTP does not require another code; logging out and logging in again does.

Customers can request an email change from **My Profile**. The current login email remains active until a code sent to the new address is verified; the Customer profile API treats `email` as read-only so it cannot bypass this confirmation flow. Pending change codes can be resent from the profile page after the same cooldown.

The Customer/Owner/Admin and Django Admin login pages include **Forgot Password?**. Password reset uses separate fields on the existing database-backed `VerificationState`, while sharing the secure OTP generation, expiry, attempt and resend limits. The site gives the same response for registered and unregistered email addresses. A valid six-digit code expires in five minutes, permits five incorrect attempts, and can be resent after 60 seconds (up to five additional codes per hour). After code verification, the reset session expires after five minutes. Saving a new password uses Django's configured validators and password hashers, invalidates the reset session, pending login OTP and API tokens, and invalidates existing Django sessions through the changed password hash.

The project uses Django's SMTP email backend. Configure `EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend`, `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL` in the ignored local `.env` or deployment secret environment. For Gmail, use `smtp.gmail.com`, port `587`, TLS enabled, your full Gmail address, and a Google App Password (not your regular Gmail password). Never commit `.env` or share SMTP credentials. If SMTP delivery fails, the account remains unverified, the undelivered code is invalidated, and the UI/API reports the failure; request another code after the resend cooldown.

### Premium expiry

Configure plan prices and 30-, 60-, or 90-day durations in the subscription-plan administration interface; no premium prices are hardcoded. Schedule `python manage.py expire_premium_listings` at least daily. Only approved listings are eligible for featured placement, and expired plans are downgraded automatically when the command runs.

### REST API

API tokens are returned by registration and only after successful login OTP confirmation. Send `Authorization: Token <token>` on authenticated requests. Browse generated documentation at `/api/docs/` and the OpenAPI document at `/api/schema/`.

- Authentication: `POST /api/auth/register/`; `POST /api/auth/login/` with username/email and password starts login verification and returns an opaque `challenge_id` (not a token); `POST /api/auth/login/verify/` with `{"challenge_id":"…","code":"123456"}` returns a token; `POST /api/auth/login/resend/` with the challenge ID resends the code; `POST /api/auth/logout/`; `GET|PATCH /api/auth/profile/`. Profile email is read-only and Customer email changes use the verified profile workflow. Authenticated registration-email verification uses `POST /api/auth/verification/email/` to request/resend a code and `POST /api/auth/verification/email/confirm/` with `{"code":"123456"}` to verify. Phone numbers are contact information only.
- Properties: `GET /api/properties/`, `GET /api/properties/{id}/`, `GET /api/properties/categories/`. Listing supports location, city, category, gender, rent, beds, facilities, and ordering filters. Property responses include ordered image data.
- Bookings: `GET|POST /api/bookings/`, `GET /api/bookings/{id}/`, `POST /api/bookings/{id}/cancel/`
- Extensions: `GET|POST /api/extensions/`; payment must be captured before the extension updates the booking term.
- Payments: `GET /api/payments/`, `POST /api/payments/orders/`, `POST /api/payments/{id}/verify/`; online order requests accept exactly one booking, extension, or subscription ID.
- Monthly rent: `GET /api/rent-invoices/`, `GET /api/rent-invoices/{id}/`; remaining rent is paid offline at the property, and an Owner confirms receipt with `POST /api/rent-invoices/{id}/confirm-offline/`.
- Rent refunds: staff can request a full or partial refund of a captured rent payment at `/payments/staff/payments/{payment_id}/refund/`; the request is capped at the captured, not-yet-refunded balance.
- Refunds: `GET /api/refunds/` for the authenticated customer's refunds; staff accounts can view all.
- Reviews: `GET|POST /api/reviews/` and `GET /api/reviews/{id}/`
- Favourites: `GET|POST /api/favourites/`, `DELETE /api/favourites/{id}/`
- Notifications: `GET /api/notifications/`, `POST /api/notifications/{id}/mark_read/`

List endpoints use page-number pagination. Only the authenticated user's bookings, payments, refunds, favourites, and notifications are returned, except staff access where explicitly allowed.

### Production deployment checklist

- Supply a strong `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, `DATABASE_URL` for PostgreSQL, and `CSRF_TRUSTED_ORIGINS`; configure HTTPS at the reverse proxy/load balancer. Enable `SECURE_HSTS_INCLUDE_SUBDOMAINS` only when every subdomain is HTTPS; HSTS preload is intentionally opt-in after validating domain eligibility.
- Configure SMTP, Razorpay sandbox credentials/webhook, Cloudinary, and the restricted Maps browser key before enabling those features. Set `DATABASE_URL` to PostgreSQL; SQLite is deliberately development-only.
- Run `python manage.py migrate`, `python manage.py collectstatic --noinput`, and `python manage.py check --deploy` as part of deployment. Back up the database and media before applying migrations or moving media.
- Run the web app with a production WSGI server; schedule both `reconcile_razorpay_payments` and `expire_premium_listings`. Monitor failed/reconciliation-state payments, refunds, webhook events, and delivery errors.
- Also schedule `python manage.py send_rent_reminders --window-days 3` daily. Use a single scheduler/worker policy across the deployment; the database enforces one reminder per invoice, channel and day.
- Keep secrets in the hosting provider's secret manager/environment, not in source control or client-side code.

### Preserved legacy listings

The older property schema remains intact; no property was transferred because none of the nine legacy owner identities uniquely matched the verified active Owner. The ID-only reconciliation report is [reports/legacy-property-mapping.csv](./reports/legacy-property-mapping.csv). It records legacy image, booking, favourite and inquiry counts and the blockers that require manual confirmation. In particular, legacy room counts and token amounts have not been guessed. The three legacy image files remain in local media.

The current local database audit found 9 legacy properties, 3 legacy property images, and no legacy bookings; all 9 owner mappings remain unresolved. None were transferred or reassigned. The mapping CSV is database-derived and intentionally ignored by Git.

## Checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py test
python manage.py collectstatic --noinput
python manage.py spectacular --validate --file nul
```
