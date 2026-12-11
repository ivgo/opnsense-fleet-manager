# pgBackRest PostgreSQL Backup

Резервное копирование PostgreSQL с использованием pgBackRest 2.54.2.

## Архитектура

- **postgres контейнер**: PostgreSQL 16 + pgBackRest CLI, репозиторий на volume `ofme-pgbackrest`
- **worker контейнер**: Инициирует backup через `docker exec` в postgres контейнер
- **Docker API proxy**: `docker-socket-proxy` разрешает только containers/exec/post;
  worker не получает raw `docker.sock` и не работает от root
- **Хранилище**: локальная файловая система (posix)

## Конфигурация

### postgres.Dockerfile
- База: `postgres:16-bookworm` (Debian)
- pgBackRest собирается из исходников (release/2.54.2)
- Зависимости для сборки удаляются после компиляции

### pgbackrest.conf
```ini
[global]
repo1-path=/var/lib/pgbackrest
spool-path=/var/spool/pgbackrest
repo1-retention-full=2
repo1-retention-diff=7
repo1-type=posix
compress-type=gz
compress-level=3

[ofme]
pg1-path=/var/lib/postgresql/data
pg1-port=5432
pg1-user=ofme
pg1-database=ofme
```

### docker-compose.yml
PostgreSQL service:
- `archive_mode=on`
- `archive_command=pgbackrest --stanza=ofme archive-push %p`

Worker service:
- Подключается к `docker-socket-proxy` (`DOCKER_HOST=tcp://docker-socket-proxy:2375`),
  а не к `/var/run/docker.sock`
- Работает от непривилегированного пользователя `ofme`; proxy разрешает только
  `CONTAINERS`, `EXEC` и `POST`, остальные секции Docker API запрещены
- `PGBACKREST_CONTAINER=ofme-postgres` задаёт контейнер, в котором запускается CLI

## Использование

### Инициализация (после первого запуска)
```bash
# Создать stanza
docker compose exec postgres pgbackrest --stanza=ofme stanza-create

# Обновление с версии, где репозиторий был в слое контейнера postgres:
# скопируйте старый репозиторий до пересоздания контейнера.
docker compose exec postgres tar -C /var/lib -czf /tmp/pgbackrest-legacy.tgz pgbackrest
docker compose cp postgres:/tmp/pgbackrest-legacy.tgz ./pgbackrest-legacy.tgz
# После запуска новой версии распакуйте его в volume и повторите stanza-create.
docker compose cp ./pgbackrest-legacy.tgz postgres:/tmp/pgbackrest-legacy.tgz
docker compose exec -u root postgres tar -C /var/lib -xzf /tmp/pgbackrest-legacy.tgz
docker compose exec -u root postgres chown -R postgres:postgres /var/lib/pgbackrest
docker compose exec postgres pgbackrest --stanza=ofme info
docker compose exec postgres pgbackrest --stanza=ofme stanza-create

# Проверить права на репозиторий
docker compose exec postgres ls -ld /var/lib/pgbackrest
```

### Запуск backup
```bash
# Полный backup
docker compose exec postgres pgbackrest --stanza=ofme --type=full backup

# Инкрементальный backup
docker compose exec postgres pgbackrest --stanza=ofme --type=incr backup

# Через worker (из Python)
from app.workers.pgbackrest import _run_backup
result = _run_backup("full")  # или "diff", "incr"
```

### Проверка статуса
```bash
docker compose exec postgres pgbackrest --stanza=ofme info
```

## Worker Integration

Python worker вызывает pgBackRest через docker exec (от пользователя `postgres`):

```python
def _run_pgbackrest(*args: str) -> dict[str, Any]:
    cmd = ["docker", "exec", "-u", "postgres", "ofme-postgres", "pgbackrest", *args]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    ...
```

## Retention Policy

- **2 полных backup** сохраняются
- **7 дифференциальных backup** между полными
- Старые backup удаляются автоматически после каждого backup

## Восстановление

```bash
# Stop PostgreSQL
docker compose stop postgres

# Восстановить на момент полного backup
docker compose run --rm postgres pgbackrest --stanza=ofme --type=full restore

# Или на момент инкрементального backup
docker compose run --rm postgres pgbackrest --stanza=ofme --set=20261030-074917F_20261030-074957I restore

# Запустить PostgreSQL
docker compose up -d postgres
```

## Troubleshooting

### Archive permission errors
```bash
docker compose run --rm -u root postgres chown -R postgres:postgres /var/lib/pgbackrest
```

### Проверка WAL архивирования
```bash
docker compose exec postgres ls -la /var/lib/pgbackrest/archive/ofme/
docker compose exec postgres pgbackrest --stanza=ofme info
```

### Backup без проверки archive (для тестирования)
```bash
docker compose exec postgres pgbackrest --stanza=ofme --type=full --no-archive-check backup
```
