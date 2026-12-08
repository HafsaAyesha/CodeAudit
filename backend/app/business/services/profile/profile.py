"""Profile, password and application settings of the signed-in user (FR3.1 to FR3.4, FR3.6)."""

from app.business.entities import User, UserSession
from app.business.exceptions import BusinessError, DuplicateRecord, ErrorKind
from app.business.services.authentication import sessions
from app.business.services.profile.accounts import account_has_running_work, delete_account
from app.business.transactions import UnitOfWork
from app.persistence.repositories import users
from app.persistence.security.hashing import hash_password, verify_password

EMAIL_TAKEN = "Email already registered."
WORK_RUNNING = "Wait for running jobs to finish before deleting your account."


def _email_taken() -> BusinessError:
    return BusinessError(
        ErrorKind.CONFLICT, "email_taken", EMAIL_TAKEN, fields={"email": EMAIL_TAKEN}
    )


def update_profile(
    uow: UnitOfWork, user: User, full_name: str, email: str, current_password: str | None
) -> User:
    """FR3.2. Changing the email requires the current password (E3.3)."""
    if email != user.email:
        if not current_password or not verify_password(user.password_hash, current_password):
            raise BusinessError(
                ErrorKind.BAD_REQUEST,
                "wrong_password",
                "Enter your current password to change your email.",
                fields={"current_password": "Current password is incorrect."},
            )
        if users.email_taken(uow, email, except_user_id=user.id):
            raise _email_taken()
    user.full_name = full_name
    user.email = email
    try:
        users.save(uow, user)
        uow.commit()
    except DuplicateRecord as exc:  # another account took the email meanwhile
        raise _email_taken() from exc
    return user


def change_password(
    uow: UnitOfWork, user: User, session: UserSession, current_password: str, new_password: str
) -> None:
    """FR3.3, E3.4, E3.5. Other sessions end so a stolen session can't outlive the change."""
    if not verify_password(user.password_hash, current_password):
        raise BusinessError(
            ErrorKind.BAD_REQUEST,
            "wrong_password",
            "Current password is incorrect.",
            fields={"current_password": "Current password is incorrect."},
        )
    if verify_password(user.password_hash, new_password):
        message = "New password must differ from your current password."
        raise BusinessError(
            ErrorKind.BAD_REQUEST, "same_password", message, fields={"new_password": message}
        )
    user.password_hash = hash_password(new_password)
    users.save(uow, user)
    sessions.end_all_sessions(uow, user.id, except_id=session.id)
    uow.commit()


def update_settings(
    uow: UnitOfWork, user: User, theme: str, default_findings_filters: dict
) -> User:
    """FR3.4, E3.6: theme and default findings filters."""
    user.theme = theme
    user.default_findings_filters = default_findings_filters
    users.save(uow, user)
    uow.commit()
    return user


def has_running_work(uow: UnitOfWork, user: User) -> bool:
    """E3.8: lets Delete Account say at once that deletion has to wait."""
    return account_has_running_work(uow, user)


def delete_own_account(uow: UnitOfWork, user: User, password: str) -> None:
    """FR3.6, E3.8 to E3.10: permanent deletion after password confirmation."""
    if account_has_running_work(uow, user):
        raise BusinessError(ErrorKind.CONFLICT, "work_running", WORK_RUNNING)
    if not verify_password(user.password_hash, password):
        raise BusinessError(
            ErrorKind.BAD_REQUEST,
            "wrong_password",
            "Password is incorrect.",
            fields={"password": "Password is incorrect."},
        )
    delete_account(uow, user)
