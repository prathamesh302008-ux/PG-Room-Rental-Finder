import csv
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = "Create an ID-only reconciliation report for preserved legacy listings."

    def add_arguments(self, parser):
        parser.add_argument(
            "--output",
            default="reports/legacy-property-mapping.csv",
            help="CSV report path, relative to the project root by default.",
        )

    def handle(self, *args, **options):
        tables = set(connection.introspection.table_names())
        if "properties_property" not in tables:
            self.stdout.write("No legacy properties_property table exists.")
            return

        with connection.cursor() as cursor:
            columns = {
                column.name
                for column in connection.introspection.get_table_description(
                    cursor,
                    "properties_property",
                )
            }
        required_columns = {"id", "owner_id", "status", "is_approved"}
        if not required_columns.issubset(columns):
            self.stdout.write(
                "The properties_property table does not match the legacy schema; "
                "it was left untouched."
            )
            return

        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT id, owner_id, status, is_approved "
                "FROM properties_property ORDER BY id"
            )
            properties = cursor.fetchall()
            owners = {}
            for _, owner_id, _, _ in properties:
                if owner_id not in owners:
                    owners[owner_id] = self._owner_identity(owner_id, tables)

            rows = []
            for property_id, owner_id, status_value, is_approved in properties:
                candidate_ids = owners[owner_id]["candidate_ids"]
                blockers = []
                if len(candidate_ids) != 1:
                    blockers.append("owner identity is unresolved")
                blockers.extend(
                    [
                        "booking token amount must be configured from an authorized source",
                        "legacy room counts require confirmation as bed counts",
                    ]
                )
                rows.append(
                    {
                        "legacy_property_id": property_id,
                        "legacy_owner_user_id": owner_id,
                        "legacy_owner_profile_role": owners[owner_id]["role"],
                        "active_owner_candidate_ids": ";".join(
                            str(value) for value in candidate_ids
                        ),
                        "legacy_status": status_value,
                        "legacy_is_approved": bool(is_approved),
                        "image_count": self._count_for_property(
                            cursor,
                            "properties_propertyimage",
                            property_id,
                            tables,
                        ),
                        "booking_count": self._count_for_property(
                            cursor,
                            "bookings_booking",
                            property_id,
                            tables,
                        ),
                        "favorite_count": self._count_for_property(
                            cursor,
                            "properties_favorite",
                            property_id,
                            tables,
                        ),
                        "inquiry_count": self._count_for_property(
                            cursor,
                            "properties_inquiry",
                            property_id,
                            tables,
                        ),
                        "resolution": (
                            "candidate requires manual confirmation"
                            if len(candidate_ids) == 1
                            else "unresolved; source record preserved"
                        ),
                        "blockers": "; ".join(blockers),
                    }
                )

        output = Path(options["output"])
        if not output.is_absolute():
            output = settings.BASE_DIR / output
        output.parent.mkdir(parents=True, exist_ok=True)
        fieldnames = list(rows[0]) if rows else [
            "legacy_property_id",
            "legacy_owner_user_id",
            "legacy_owner_profile_role",
            "active_owner_candidate_ids",
            "legacy_status",
            "legacy_is_approved",
            "image_count",
            "booking_count",
            "favorite_count",
            "inquiry_count",
            "resolution",
            "blockers",
        ]
        with output.open("w", newline="", encoding="utf-8") as report:
            writer = csv.DictWriter(report, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(rows)

        unresolved = sum(
            row["resolution"].startswith("unresolved")
            for row in rows
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Audited {len(rows)} legacy listings; {unresolved} have no unique "
                f"verified Owner identity. Report: {output}"
            )
        )

    def _owner_identity(self, legacy_owner_id, tables):
        result = {"role": "", "candidate_ids": []}
        if "auth_user" not in tables:
            return result
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT username, email FROM auth_user WHERE id = %s",
                [legacy_owner_id],
            )
            legacy = cursor.fetchone()
            if not legacy:
                return result
            username, email = legacy
            if "accounts_userprofile" in tables:
                cursor.execute(
                    "SELECT role FROM accounts_userprofile WHERE user_id = %s",
                    [legacy_owner_id],
                )
                profile = cursor.fetchone()
                result["role"] = profile[0] if profile else ""
            if "accounts_user" not in tables or "owners_ownerprofile" not in tables:
                return result
            cursor.execute(
                """
                SELECT active.id
                FROM accounts_user active
                JOIN owners_ownerprofile owner_profile
                  ON owner_profile.user_id = active.id
                WHERE active.username = %s
                  AND lower(active.email) = lower(%s)
                  AND active.role = 'OWNER'
                  AND owner_profile.is_verified = 1
                """,
                [username, email],
            )
            result["candidate_ids"] = [row[0] for row in cursor.fetchall()]
        return result

    @staticmethod
    def _count_for_property(cursor, table, property_id, tables):
        if table not in tables:
            return 0
        cursor.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE property_id = %s',
            [property_id],
        )
        return cursor.fetchone()[0]
