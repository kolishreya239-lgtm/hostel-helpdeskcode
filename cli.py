"""CLI utilities for initializing database schema, seeding demo data, and creating staff accounts."""

from __future__ import annotations

import argparse
import getpass
import sys
from datetime import timedelta

from app import create_app
from app.models import MaintenanceRequest, RequestEvent, RequestUpdate, User, db, utcnow
from app.security import hash_password


def seed_demo_data() -> dict:
    """Insert fictional demo student/staff accounts and realistic sample requests idempotently."""
    now = utcnow()

    demo_users = [
        {
            "email": "warden@hostelhelpdesk.demo",
            "full_name": "Priya Nair",
            "password": "StaffDemo!2026",
            "role": "staff",
            "staff_title": "Senior Hostel Warden",
        },
        {
            "email": "tech@hostelhelpdesk.demo",
            "full_name": "Rohan Kulkarni",
            "password": "TechDemo!2026",
            "role": "staff",
            "staff_title": "Maintenance Supervisor",
        },
        {
            "email": "aarav.student@hostelhelpdesk.demo",
            "full_name": "Aarav Mehta",
            "password": "StudentDemo!2026",
            "role": "student",
            "hostel_block": "Block A",
            "room_number": "A-204",
        },
        {
            "email": "diya.student@hostelhelpdesk.demo",
            "full_name": "Diya Sharma",
            "password": "StudentDemo!2026",
            "role": "student",
            "hostel_block": "Block C",
            "room_number": "C-112",
        },
    ]

    users_by_email: dict[str, User] = {}
    created_users = 0
    for spec in demo_users:
        existing = User.query.filter_by(email=spec["email"]).first()
        if existing is None:
            existing = User(
                email=spec["email"],
                full_name=spec["full_name"],
                password_hash=hash_password(spec["password"]),
                role=spec["role"],
                hostel_block=spec.get("hostel_block"),
                room_number=spec.get("room_number"),
                staff_title=spec.get("staff_title"),
                is_demo=True,
                created_at=now - timedelta(days=7),
            )
            db.session.add(existing)
            db.session.flush()
            created_users += 1
        users_by_email[spec["email"]] = existing

    warden = users_by_email["warden@hostelhelpdesk.demo"]
    tech = users_by_email["tech@hostelhelpdesk.demo"]
    aarav = users_by_email["aarav.student@hostelhelpdesk.demo"]
    diya = users_by_email["diya.student@hostelhelpdesk.demo"]

    demo_requests = [
        {
            "tracking_number": "HD-2026-0001",
            "student": aarav,
            "title": "Exposed sparking switchboard near Block A 2nd floor stairs",
            "description": "The corridor light switchboard sparks intermittently when toggled after rain moisture.",
            "category": "safety",
            "hostel_block": "Block A",
            "room_number": "A-204 Corridor",
            "urgency": "high",
            "status": "New",
            "created_at": now - timedelta(hours=6),
            "first_responded_at": None,
            "resolved_at": None,
            "assigned_staff": None,
            "assigned_note": None,
            "updates": [],
        },
        {
            "tracking_number": "HD-2026-0002",
            "student": diya,
            "title": "Continuous hot water pipe leak under washbasin",
            "description": "Angle valve under the sink drips steadily and has started pooling near the doorway.",
            "category": "plumbing",
            "hostel_block": "Block C",
            "room_number": "C-112",
            "urgency": "high",
            "status": "In Progress",
            "created_at": now - timedelta(hours=10),
            "first_responded_at": now - timedelta(hours=8, minutes=30),
            "resolved_at": None,
            "assigned_staff": tech,
            "assigned_note": "Campus Plumbing Team",
            "updates": [
                (
                    warden,
                    "staff",
                    False,
                    "Acknowledged and routed to Campus Plumbing Team for valve replacement today.",
                    now - timedelta(hours=8, minutes=30),
                ),
                (
                    tech,
                    "staff",
                    True,
                    "Shut off local isolation valve; fetching 15mm brass tee from central store.",
                    now - timedelta(hours=5),
                ),
            ],
        },
        {
            "tracking_number": "HD-2026-0003",
            "student": aarav,
            "title": "Wi-Fi access point drops packets every evening",
            "description": "5 GHz SSID on Block A Floor 2 disconnects every 10 minutes between 8 PM and midnight.",
            "category": "Wi-Fi",
            "hostel_block": "Block A",
            "room_number": "A-204",
            "urgency": "medium",
            "status": "Waiting for Parts",
            "created_at": now - timedelta(hours=36),
            "first_responded_at": now - timedelta(hours=30),
            "resolved_at": None,
            "assigned_staff": tech,
            "assigned_note": "IT Networking Vendor",
            "updates": [
                (
                    tech,
                    "staff",
                    False,
                    "Diagnosed faulty PoE injector on AP-A2. Replacement injector ordered from IT store.",
                    now - timedelta(hours=30),
                ),
            ],
        },
        {
            "tracking_number": "HD-2026-0004",
            "student": diya,
            "title": "Study chair backrest hinge cracked",
            "description": "The wooden backrest screw mount on the room study chair came loose and wobbles.",
            "category": "furniture",
            "hostel_block": "Block C",
            "room_number": "C-112",
            "urgency": "low",
            "status": "Acknowledged",
            "created_at": now - timedelta(hours=55),
            "first_responded_at": now - timedelta(hours=40),
            "resolved_at": None,
            "assigned_staff": warden,
            "assigned_note": "Carpenter Round - Thursday",
            "updates": [
                (
                    warden,
                    "staff",
                    False,
                    "Added to the scheduled carpentry inspection list.",
                    now - timedelta(hours=40),
                )
            ],
        },
        {
            "tracking_number": "HD-2026-0005",
            "student": aarav,
            "title": "Ceiling fan capacitor buzzing loudly at low speed",
            "description": "Room ceiling fan hums loudly on speed 1 and 2 and barely spins.",
            "category": "electrical",
            "hostel_block": "Block A",
            "room_number": "A-204",
            "urgency": "medium",
            "status": "Resolved",
            "created_at": now - timedelta(days=3),
            "first_responded_at": now - timedelta(days=3) + timedelta(hours=2),
            "resolved_at": now - timedelta(days=3) + timedelta(hours=9),
            "assigned_staff": tech,
            "assigned_note": "Campus Electrician",
            "updates": [
                (
                    tech,
                    "staff",
                    False,
                    "Replaced 2.5uF fan capacitor and tested all speed steps. Issue resolved.",
                    now - timedelta(days=3) + timedelta(hours=9),
                )
            ],
        },
        {
            "tracking_number": "HD-2026-0006",
            "student": diya,
            "title": "Common washroom drain clogged on Floor 1",
            "description": "Water backs up near the shower drain in Block C Floor 1 east wing.",
            "category": "cleaning",
            "hostel_block": "Block C",
            "room_number": "C-1F Washroom",
            "urgency": "medium",
            "status": "Resolved",
            "created_at": now - timedelta(days=5),
            "first_responded_at": now - timedelta(days=5) + timedelta(hours=3),
            "resolved_at": now - timedelta(days=5) + timedelta(hours=11),
            "assigned_staff": warden,
            "assigned_note": "Housekeeping & Drain Crew",
            "updates": [
                (
                    warden,
                    "staff",
                    False,
                    "Drain cleared and sanitized by housekeeping crew.",
                    now - timedelta(days=5) + timedelta(hours=11),
                )
            ],
        },
    ]

    created_requests = 0
    for spec in demo_requests:
        if MaintenanceRequest.query.filter_by(tracking_number=spec["tracking_number"]).first():
            continue

        req = MaintenanceRequest(
            tracking_number=spec["tracking_number"],
            student_id=spec["student"].id,
            assigned_staff_id=spec["assigned_staff"].id if spec["assigned_staff"] else None,
            assigned_note=spec["assigned_note"],
            title=spec["title"],
            description=spec["description"],
            category=spec["category"],
            hostel_block=spec["hostel_block"],
            room_number=spec["room_number"],
            urgency=spec["urgency"],
            status=spec["status"],
            is_demo=True,
            first_responded_at=spec["first_responded_at"],
            resolved_at=spec["resolved_at"],
            created_at=spec["created_at"],
            updated_at=spec["resolved_at"] or spec["first_responded_at"] or spec["created_at"],
        )
        db.session.add(req)
        db.session.flush()

        db.session.add(
            RequestEvent(
                request_id=req.id,
                actor_id=spec["student"].id,
                actor_name=spec["student"].full_name,
                actor_role="student",
                event_type="created",
                summary="Demo request submitted",
                details=f"Category: {spec['category']} · Urgency: {spec['urgency'].title()} · {spec['hostel_block']}, Room {spec['room_number']}",
                is_internal=False,
                created_at=spec["created_at"],
            )
        )

        for author, role, is_internal, body, ts in spec["updates"]:
            db.session.add(
                RequestUpdate(
                    request_id=req.id,
                    author_id=author.id,
                    author_role=role,
                    body=body,
                    is_internal=is_internal,
                    created_at=ts,
                )
            )
            db.session.add(
                RequestEvent(
                    request_id=req.id,
                    actor_id=author.id,
                    actor_name=author.full_name,
                    actor_role=role,
                    event_type="internal_note" if is_internal else "public_update",
                    summary="Internal staff note added" if is_internal else "Staff posted public update",
                    details=body,
                    is_internal=is_internal,
                    created_at=ts,
                )
            )

        created_requests += 1

    db.session.commit()
    return {"created_users": created_users, "created_requests": created_requests}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hostel Helpdesk management CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="Create database tables")
    sub.add_parser("seed", help="Seed fictional demo accounts and sample requests")

    staff_cmd = sub.add_parser("create-staff", help="Create an authorized staff account")
    staff_cmd.add_argument("--email", required=True, help="Staff email address")
    staff_cmd.add_argument("--name", required=True, help="Staff full name")
    staff_cmd.add_argument("--title", default="Hostel Staff", help="Staff role title")
    staff_cmd.add_argument("--password", help="Password (prompted securely if omitted)")

    args = parser.parse_args(argv)
    app = create_app()

    if not app.config.get("BACKEND_CONFIGURED"):
        missing = ", ".join(app.config.get("MISSING_ENV_VARS", []))
        print(
            f"ERROR: Backend environment variables are not configured ({missing}).\n"
            "Copy .env.example to .env and configure DATABASE_URL and SECRET_KEY first.",
            file=sys.stderr,
        )
        return 1

    with app.app_context():
        if args.command == "init-db":
            db.create_all()
            print("Database schema initialized successfully.")
            return 0

        if args.command == "seed":
            db.create_all()
            result = seed_demo_data()
            print(
                f"Demo seed complete: {result['created_users']} users added, "
                f"{result['created_requests']} demo requests added."
            )
            return 0

        if args.command == "create-staff":
            db.create_all()
            email = args.email.strip().lower()
            if User.query.filter_by(email=email).first() is not None:
                print(f"ERROR: Account with email '{email}' already exists.", file=sys.stderr)
                return 1
            password = args.password or getpass.getpass("Enter password (min 8 chars): ")
            if len(password) < 8:
                print("ERROR: Password must be at least 8 characters.", file=sys.stderr)
                return 1
            user = User(
                email=email,
                full_name=args.name.strip(),
                staff_title=args.title.strip(),
                role="staff",
                password_hash=hash_password(password),
                is_demo=False,
            )
            db.session.add(user)
            db.session.commit()
            print(f"Staff account created for {user.full_name} ({user.email}).")
            return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
