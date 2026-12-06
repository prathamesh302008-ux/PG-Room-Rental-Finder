# PG Room Rental Finder

A Django platform for customers to discover monthly PG and room listings in Maharashtra, and for verified owners to manage listings and bookings.

## Current functionality

- Customer registration, login, profile and role-based dashboards
- A single, admin-verified Owner registration workflow
- Property listing, image uploads, moderation, search, filters and pagination
- Monthly bookings, paid extensions, availability updates and the configured cancellation refund policy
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

3. Configure local environment variables from `.env.example` in your shell or hosting environment.
4. Apply migrations:

   ```powershell
   python manage.py migrate
   ```

5. Create an administrator and start the local server:

   ```powershell
   python manage.py createsuperuser
   python manage.py runserver
   ```

## Production configuration

Set `DEBUG=False`, `SECRET_KEY`, `ALLOWED_HOSTS`, and `DATABASE_URL` in the deployment environment. Configure an email service and third-party credentials before enabling the related integrations. `.env` is ignored by Git; do not commit credentials.

### Razorpay sandbox and refunds

1. Use Razorpay **Test Mode** credentials in `RAZORPAY_KEY_ID` (`rzp_test_...`) and `RAZORPAY_KEY_SECRET`. `RAZORPAY_LIVE_PAYMENTS_ENABLED` defaults to `False`; live-prefixed keys are rejected until the sandbox flow has been tested and the operator explicitly enables live payments.
2. Set `BOOKING_TOKEN_AMOUNT` to a positive decimal amount for a platform-wide token override, or configure the token amount on each listing. If unset or zero, the listing amount is used.
3. Configure `RAZORPAY_WEBHOOK_SECRET` to the webhook secret configured in Razorpay. Register `https://<your-domain>/payments/webhooks/razorpay/` and subscribe to `payment.captured`, `payment.failed`, `refund.processed`, and `refund.failed`. The endpoint checks `X-Razorpay-Signature` and `X-Razorpay-Event-Id`; retries of processed event IDs are idempotent.
4. Customer cancellation invokes the configured Razorpay refund policy. Staff can also create a full or partial refund from the booking administration flow and retry only a confirmed failed refund. Uncertain gateway outcomes are retained for reconciliation instead of blindly resubmitted.
5. Schedule `python manage.py reconcile_razorpay_payments` every few minutes. It fetches payment records for stale pending Razorpay orders and applies only gateway-confirmed captured or failed states. Use `--older-than-minutes` and `--batch-size` to tune each run.

The application does not include credentials and this development environment has not completed a real Razorpay sandbox transaction or refund. Never use live credentials until sandbox orders, captures, failures, refunds, reconciliation, and webhook retries have been validated separately.

### Cloudinary media

Set `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET`. Keep `USE_CLOUDINARY_STORAGE=False` for local development. For a production cutover, enable `USE_CLOUDINARY_STORAGE=True` consistently across web and worker instances, then run `python manage.py migrate_property_media_to_cloudinary --dry-run` followed by the command without `--dry-run`. The command retains local source files and migrates active and legacy image references; back up the database and media first. Cloudinary has not been configured or uploaded to in this environment.

### Google Maps

Set `GOOGLE_MAPS_API_KEY` to a browser key restricted by HTTP referrer and the required Maps JavaScript API settings. It is intentionally public to the browser and must not be treated as a private server secret. Missing keys leave text/location search available and omit interactive maps.

### Email and phone verification

Email verification uses signed, 24-hour links sent through Django's configured email backend. In production, configure `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_USE_TLS`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, and `DEFAULT_FROM_EMAIL`; production defaults to Django SMTP rather than the development console backend. Phone verification sends expiring, one-time codes through Twilio Messaging. Configure `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, and `TWILIO_FROM_NUMBER`. Codes are hashed at rest, limited to five attempts, and resend requests are throttled. Provider credentials are absent here, so delivery has not been tested with a real SMTP or Twilio account.

### Premium expiry

Configure plan prices and 30-, 60-, or 90-day durations in the subscription-plan administration interface; no premium prices are hardcoded. Schedule `python manage.py expire_premium_listings` at least daily. Only approved listings are eligible for featured placement, and expired plans are downgraded automatically when the command runs.

### REST API

API tokens are returned by registration and login. Send `Authorization: Token <token>` on authenticated requests. Browse generated documentation at `/api/docs/` and the OpenAPI document at `/api/schema/`.

- Authentication: `POST /api/auth/register/`, `POST /api/auth/login/`, `POST /api/auth/logout/`, `GET|PATCH /api/auth/profile/`; authenticated verification requests use `POST /api/auth/verification/email/`, `POST /api/auth/verification/phone/`, and `POST /api/auth/verification/phone/confirm/`. Email confirmation follows the signed link.
- Properties: `GET /api/properties/`, `GET /api/properties/{id}/`, `GET /api/properties/categories/`. Listing supports location, city, category, gender, rent, beds, facilities, coordinates/radius, and ordering filters. Property responses include ordered image data.
- Bookings: `GET|POST /api/bookings/`, `GET /api/bookings/{id}/`, `POST /api/bookings/{id}/cancel/`
- Extensions: `GET|POST /api/extensions/`; payment must be captured before the extension updates the booking term.
- Payments: `GET /api/payments/`, `POST /api/payments/orders/`, `POST /api/payments/{id}/verify/`; order requests accept exactly one booking, extension, or subscription ID.
- Refunds: `GET /api/refunds/` for the authenticated customer's refunds; staff accounts can view all.
- Reviews: `GET|POST /api/reviews/` and `GET /api/reviews/{id}/`
- Favourites: `GET|POST /api/favourites/`, `DELETE /api/favourites/{id}/`
- Notifications: `GET /api/notifications/`, `POST /api/notifications/{id}/mark_read/`

List endpoints use page-number pagination. Only the authenticated user's bookings, payments, refunds, favourites, and notifications are returned, except staff access where explicitly allowed.

### Production deployment checklist

- Supply a strong `SECRET_KEY`, `DEBUG=False`, `ALLOWED_HOSTS`, `DATABASE_URL` for PostgreSQL, and `CSRF_TRUSTED_ORIGINS`; configure HTTPS at the reverse proxy/load balancer.
- Configure SMTP, Twilio, Razorpay sandbox credentials/webhook, Cloudinary, and the restricted Maps browser key before enabling those features.
- Run `python manage.py migrate`, `python manage.py collectstatic --noinput`, and `python manage.py check --deploy` as part of deployment. Back up the database and media before applying migrations or moving media.
- Run the web app with a production WSGI server; schedule both `reconcile_razorpay_payments` and `expire_premium_listings`. Monitor failed/reconciliation-state payments, refunds, webhook events, and delivery errors.
- Keep secrets in the hosting provider's secret manager/environment, not in source control or client-side code.

### Preserved legacy listings

The older property schema remains intact; no property was transferred because none of the nine legacy owner identities uniquely matched the verified active Owner. The ID-only reconciliation report is [reports/legacy-property-mapping.csv](./reports/legacy-property-mapping.csv). It records legacy image, booking, favourite and inquiry counts and the blockers that require manual confirmation. In particular, legacy room counts and token amounts have not been guessed. The three legacy image files remain in local media.

## Checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py test
python manage.py collectstatic --noinput
python manage.py spectacular --validate --file nul
```
