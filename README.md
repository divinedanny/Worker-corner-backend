# WorkersCorner Backend

Django REST API for WorkersCorner - a multi-tiered service marketplace platform connecting Customers with Individual Handymen, Providers, and System Admins across Primary, Secondary, and Tertiary classifications.

## Features

- **Authentication & RBAC**: JWT-based auth with role claims (Admin, Provider, Individual, Customer)
- **Vetting System**: Hierarchical approval (Admin vets Providers, Providers vet Individuals)
- **Geospatial Search**: PostGIS ST_DWithin proximity search with Redis caching
- **Service Catalog**: Dynamic pricing (hourly/daily/weekly/monthly), AI profile generation
- **Booking Engine**: 10-state state machine with Stripe escrow, debt blocker, cancellation fees
- **Real-Time Chat**: WebSocket (Django Channels + Redis) with read receipts
- **Push Notifications**: Firebase Cloud Messaging for booking lifecycle updates
- **Provider Meetings**: Weekly segmented online meetings

## Tech Stack

- **Framework**: Django 5.0 + Django REST Framework
- **Database**: PostgreSQL 16 + PostGIS extension
- **Cache**: Redis (sessions, search results, Celery broker, WebSocket adapter)
- **Queue**: Celery + Celery Beat (8 cron jobs)
- **Payments**: Stripe (PaymentIntent with manual capture, Connect payouts)
- **Real-Time**: Django Channels + Redis channel layer
- **Push**: Firebase Cloud Messaging
- **AI**: OpenAI GPT-4 for profile generation

## API Endpoints (50+)

### Authentication
- `POST /api/v1/auth/register` - Register with role auto-assignment
- `POST /api/v1/auth/login` - Login, returns JWT with role/classification claims
- `POST /api/v1/auth/forgot-password` - Password recovery
- `GET /api/v1/users/me` - Current user profile

### Taxonomy
- `GET /api/v1/taxonomy` - 22-industry tree (Primary/Secondary/Tertiary)
- `GET /api/v1/taxonomy/tree` - Hierarchical tree with service counts

### Services
- `GET /api/v1/services` - Geospatial search (lat/lng/radius + filters)
- `POST /api/v1/services` - Create service with dynamic pricing

### Bookings
- `POST /api/v1/bookings` - Create booking (with debt blocker)
- `PUT /api/v1/bookings/:id/accept` - Worker accepts
- `POST /api/v1/bookings/:id/confirm-worker` - Worker confirms completion
- `POST /api/v1/bookings/:id/confirm-customer` - Customer confirms + rating
- `POST /api/v1/bookings/:id/cancel` - Cancel with fee calculation

### Payments
- `POST /api/v1/payments/intent` - Create Stripe PaymentIntent (escrow)
- `POST /api/v1/payments/settle-debt` - Pay outstanding balance

### Chat
- `GET /api/v1/chat/threads` - List conversation threads
- `WS /ws/chat/:threadId` - Real-time WebSocket chat

### Vetting
- `GET /api/v1/vetting/providers/pending` - Admin: pending providers
- `POST /api/v1/vetting/providers/:id/decision` - Admin approve/reject

## Quick Start

### Prerequisites
- Python 3.12+
- PostgreSQL 16 + PostGIS
- Redis 7
- Stripe account
- Firebase project (for FCM)

### Setup

```bash
# 1. Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Set up environment variables
cp .env.example .env
# Edit .env with your database, Stripe, and Firebase credentials

# 4. Run migrations
python manage.py migrate

# 5. Seed taxonomy data
python manage.py seed_taxonomy

# 6. Create admin user
python manage.py create_superuser --email admin@workerscorner.com --password YourSecurePassword123!

# 7. Start development server
python manage.py runserver

# 8. Start Celery worker (separate terminal)
celery -A workerscorner worker --loglevel=info

# 9. Start Celery beat (separate terminal)
celery -A workerscorner beat --loglevel=info
```

### Environment Variables

```env
DJANGO_SECRET_KEY=your-secret-key
DATABASE_URL=postgis://user:password@localhost:5432/workerscorner
REDIS_URL=redis://localhost:6379/0
STRIPE_SECRET_KEY=sk_test_...
STRIPE_PUBLISHABLE_KEY=pk_test_...
STRIPE_WEBHOOK_SECRET=whsec_...
OPENAI_API_KEY=sk-...
FCM_SERVICE_ACCOUNT_PATH=/path/to/fcm-service-account.json
```

### Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=. --cov-report=html

# Run specific test file
pytest apps/bookings/tests.py
```

### Docker

```bash
# Start full stack
docker-compose up -d

# Run migrations
docker-compose exec backend python manage.py migrate

# View logs
docker-compose logs -f backend
```

## Project Structure

```
workerscorner/
├── workerscorner/          # Project settings, URLs, ASGI, Celery
├── apps/
│   ├── users/              # Auth, RBAC, notifications, meetings
│   ├── taxonomy/           # 22-industry tree management
│   ├── vetting/            # Provider/Individual approval workflows
│   ├── services/           # Service catalog + geospatial search
│   ├── bookings/           # Booking state machine + cancellation fees
│   ├── payments/           # Stripe escrow + financial ledger
│   └── chat/               # WebSocket chat + read receipts
├── scripts/                # Seed data, utility scripts
├── requirements.txt        # Python dependencies
└── manage.py
```

## Documentation

- API Docs: `/swagger/` or `/redoc/` (when running)
- Health Check: `GET /health/`

## License
Proprietary - WorkersCorner Team
