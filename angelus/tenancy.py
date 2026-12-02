from contextlib import contextmanager
from django.db import connection, transaction

@contextmanager
def tenant_scope(tenant):
    with transaction.atomic():
        if connection.vendor != "postgresql":
            yield
            return
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_setting('app.tenant_id', true)")
            previous = cursor.fetchone()[0] or ""
            cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [str(tenant.pk)])
        yield
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.tenant_id', %s, true)", [previous])
