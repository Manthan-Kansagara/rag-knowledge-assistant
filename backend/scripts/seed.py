from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.session import SessionLocal
from app.models.user import User, UserRole


@dataclass(frozen=True)
class DemoUserSpec:
    email: str
    full_name: str
    password: str
    role: UserRole


DEMO_USERS: tuple[DemoUserSpec, ...] = (
    DemoUserSpec(
        email="admin@example.com",
        full_name="Alex Admin",
        password="AdminDemoPassword123!",
        role=UserRole.ADMIN,
    ),
    DemoUserSpec(
        email="priya@example.com",
        full_name="Priya Sharma",
        password="UserDemoPassword123!",
        role=UserRole.USER,
    ),
    DemoUserSpec(
        email="sam@example.com",
        full_name="Sam Rivera",
        password="UserDemoPassword123!",
        role=UserRole.USER,
    ),
)


def seed_users(db: Session) -> dict[str, User]:
    """Ensure demo users exist and return them keyed by email."""
    users_by_email: dict[str, User] = {}
    created = 0
    for spec in DEMO_USERS:
        existing = db.scalar(select(User).where(User.email == spec.email))
        if existing is not None:
            users_by_email[spec.email] = existing
            continue
        user = User(
            email=spec.email,
            full_name=spec.full_name,
            password_hash=hash_password(spec.password),
            role=spec.role.value,
            is_active=True,
        )
        db.add(user)
        db.flush()
        users_by_email[spec.email] = user
        created += 1
    print(f"Users seeded: created {created} ({len(DEMO_USERS)} total demo accounts).")
    return users_by_email


def run_seed() -> None:
    """Seed fake demo users for local development and demos."""
    with SessionLocal() as db:
        seed_users(db)
        db.commit()


if __name__ == "__main__":
    run_seed()
