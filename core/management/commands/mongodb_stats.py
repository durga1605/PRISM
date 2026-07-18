"""MongoDB capacity and growth statistics report."""

from datetime import datetime
from statistics import mean

from django.core.management.base import BaseCommand
from pymongo import MongoClient


class Command(BaseCommand):
    """Print MongoDB capacity planning stats for collections."""

    help = "MongoDB Capacity Planning Report"

    MIN_DOCUMENT_COUNT = 10000

    def find_datetime_fields(self, document, prefix=""):
        """Recursively find datetime field paths in a document."""
        fields = []

        if not isinstance(document, dict):
            return fields

        for key, value in document.items():

            full_key = f"{prefix}.{key}" if prefix else key

            if isinstance(value, datetime):
                fields.append(full_key)

            elif isinstance(value, dict):
                fields.extend(
                    self.find_datetime_fields(
                        value,
                        full_key,
                    )
                )

            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        fields.extend(
                            self.find_datetime_fields(
                                item,
                                full_key,
                            )
                        )
                        break

        return fields

    def format_interval(self, seconds):
        """Format a seconds interval as human-readable text."""

        if seconds < 60:
            return f"{seconds:.2f} sec"

        if seconds < 3600:
            return f"{seconds / 60:.2f} min"

        if seconds < 86400:
            return f"{seconds / 3600:.2f} hr"

        return f"{seconds / 86400:.2f} day"

    def calculate_receive_interval(
        self,
        collection,
        date_field,
        sample_size=1000,
    ):
        """Estimate mean receive interval from recent dated docs."""
        try:

            records = list(
                collection.find(
                    {
                        date_field: {
                            "$exists": True,
                        }
                    },
                    {
                        date_field: 1,
                    },
                )
                .sort(date_field, -1)
                .limit(sample_size)
            )

            if len(records) < 2:
                return None

            intervals = []

            for i in range(len(records) - 1):

                current = records[i].get(date_field)
                previous = records[i + 1].get(date_field)

                if current and previous:

                    diff = abs((current - previous).total_seconds())

                    if diff > 0:
                        intervals.append(diff)

            if not intervals:
                return None

            return mean(intervals)

        except Exception:
            return None

    def calculate_growth(
        self,
        collection,
        date_field,
        document_count,
    ):
        """Estimate docs-per-day growth from oldest/newest timestamps."""
        try:

            oldest = collection.find_one(
                {date_field: {"$exists": True}},
                sort=[(date_field, 1)],
            )

            latest = collection.find_one(
                {date_field: {"$exists": True}},
                sort=[(date_field, -1)],
            )

            if not oldest or not latest:
                return None

            start_date = oldest.get(date_field)
            end_date = latest.get(date_field)

            if not start_date or not end_date:
                return None

            total_days = (end_date - start_date).days

            if total_days <= 0:
                return None

            avg_per_day = document_count / total_days

            return {
                "total_days": total_days,
                "avg_per_day": avg_per_day,
                "avg_per_month": avg_per_day * 30,
                "avg_per_year": avg_per_day * 365,
            }

        except Exception:
            return None

    def handle(self, *args, **options):

        mongo_uri = (
            "mongodb://otuser:0t123admin@10.100.5.4:27017/trace?authSource=admin"
        )

        client = MongoClient(mongo_uri)

        total_documents = 0
        total_data_size = 0
        total_storage_size = 0
        total_collections = 0

        for db_name in client.list_database_names():

            if db_name in [
                "admin",
                "config",
                "local",
            ]:
                continue

            try:

                db = client[db_name]

                db_stats = db.command("dbStats")

                db_documents = db_stats.get(
                    "objects",
                    0,
                )

                db_data_size = db_stats.get(
                    "dataSize",
                    0,
                )

                db_storage_size = db_stats.get(
                    "storageSize",
                    0,
                )

                total_documents += db_documents
                total_data_size += db_data_size
                total_storage_size += db_storage_size

                self.stdout.write("\n" + "-" * 120)

                self.stdout.write(f"DATABASE       : {db_name}")

                self.stdout.write(f"DOCUMENTS      : {db_documents:,}")

                self.stdout.write(
                    f"DATA SIZE      : {db_data_size / (1024 ** 3):.2f} GB"
                )

                self.stdout.write(
                    f"STORAGE SIZE   : {db_storage_size / (1024 ** 3):.2f} GB"
                )

                collections = db.list_collection_names()

                total_collections += len(collections)

                shown = 0
                skipped = 0

                for collection_name in collections:

                    try:

                        collection = db[collection_name]

                        document_count = collection.estimated_document_count()

                        if document_count < self.MIN_DOCUMENT_COUNT:
                            skipped += 1
                            continue

                        shown += 1

                        coll_stats = db.command(
                            "collStats",
                            collection_name,
                        )

                        data_size_mb = (
                            coll_stats.get(
                                "size",
                                0,
                            )
                            / 1024
                            / 1024
                        )

                        storage_size_mb = (
                            coll_stats.get(
                                "storageSize",
                                0,
                            )
                            / 1024
                            / 1024
                        )

                        self.stdout.write(
                            "\n" + " " * 2 + f"COLLECTION : {collection_name}"
                        )

                        self.stdout.write(" " * 4 + f"DOCUMENTS : {document_count:,}")

                        self.stdout.write(
                            " " * 4 + f"DATA SIZE : {data_size_mb:.2f} MB"
                        )

                        self.stdout.write(
                            " " * 4 + f"STORAGE   : {storage_size_mb:.2f} MB"
                        )

                        sample = collection.find_one()

                        if not sample:

                            self.stdout.write(" " * 4 + "STATUS    : Empty Collection")

                            continue

                        datetime_fields = self.find_datetime_fields(sample)

                        if not datetime_fields:

                            self.stdout.write(" " * 4 + "DATE FIELD: Not Found")

                            continue

                        date_field = datetime_fields[0]

                        # self.stdout.write(" " * 4 + f"DATE FIELD: {date_field}")

                        interval = self.calculate_receive_interval(
                            collection,
                            date_field,
                        )

                        if interval:

                            self.stdout.write(
                                " " * 4
                                + "RECEIVE   : "
                                + self.format_interval(interval)
                                + "/record"
                            )

                            # docs_day = int(86400 / interval)

                            # self.stdout.write(" " * 4 + f"EST/DAY   : {docs_day:,}")

                        growth = self.calculate_growth(
                            collection,
                            date_field,
                            document_count,
                        )

                        if growth:

                            self.stdout.write(
                                " " * 4 + f"AVG/DAY   : {growth['avg_per_day']:,.2f}"
                            )

                            self.stdout.write(
                                " " * 4 + f"AVG/YEAR  : {growth['avg_per_year']:,.0f}"
                            )

                    except Exception as e:

                        self.stdout.write(
                            self.style.WARNING(
                                f"Collection Error ({collection_name}) : {str(e)}"
                            )
                        )

                self.stdout.write(f"\nSHOWN   : {shown}")

                self.stdout.write(f"SKIPPED : {skipped}")

            except Exception as e:

                self.stdout.write(
                    self.style.ERROR(f"Database Error ({db_name}) : {str(e)}")
                )

        self.stdout.write("\n" + "=" * 120)

        self.stdout.write("OVERALL SUMMARY")

        self.stdout.write("=" * 120)

        self.stdout.write(f"TOTAL COLLECTIONS  : {total_collections:,}")

        self.stdout.write(f"TOTAL DOCUMENTS    : {total_documents:,}")

        self.stdout.write(
            f"TOTAL DATA SIZE    : {total_data_size / (1024 ** 3):.2f} GB"
        )

        self.stdout.write(
            f"TOTAL STORAGE SIZE : {total_storage_size / (1024 ** 3):.2f} GB"
        )

        self.stdout.write("\n" + "=" * 120)
