# Восстановление заказов в Kubernetes

Учебный проект для одноузлового kind. Скрипты создают кластер orders-lab, разворачивают MinIO и Velero, сохраняют orders и удаляют **только тестовый namespace orders** после проверок. Затем создают orders-dr и проверяют обе копии. Не используйте этот кластер для других данных. Результаты локальной проверки см. evidence/. Интеграционный прогон в среде разработки заблокирован на docker info.

## Подготовка

Требуются Docker с доступом к сокету и реестрам, make, Python 3.9+, Bash, kind 0.27.0, kubectl 1.32.x, Velero CLI 1.17.2. Рекомендуется 4 CPU, 8 ГБ памяти и 20 ГБ свободного места для Docker. Отдельно устанавливать PostgreSQL, mc или пакеты Python на хост не нужно. Для Apple Silicon выбирайте darwin-arm64. Используйте версии из [kind](https://github.com/kubernetes-sigs/kind/releases/tag/v0.27.0), [kubectl](https://kubernetes.io/docs/tasks/tools/install-kubectl-macos/), [Velero](https://github.com/velero-io/velero/releases/tag/v1.17.2). Сверьте контрольные суммы релизов. Включите Docker Desktop и дождитесь успешного ответа сервера. Не меняйте права сокета на общедоступные.

    make deps
    make doctor
    make test
    make demo

Команда make deps загружает три CLI с проверкой SHA-256 в .tools/bin без sudo. Нужен curl и доступ к GitHub и dl.k8s.io. Make и scripts/lab.py автоматически используют эти версии. Для ручных команд в терминале выполните export PATH="$PWD/.tools/bin:$PATH". Установку можно пропустить, если make doctor уже проходит. После сбоя до создания кластера очистка не нужна.

Вместо make demo можно выполнить **make record** из терминала на основном экране macOS. Требуется разрешение на запись экрана для терминала. Уберите приватные окна и уведомления. Через 5 секунд начнётся запись всего основного экрана в runs/*.mov. Проверяйте файл после остановки. Не запускайте demo повторно в уже созданном стенде.

Альтернативный вариант для чистой виртуальной машины GitHub — Actions → Isolated kind drill → Run workflow. Сценарий запускается вручную, сохраняет только таблицу времени. Пока он не запускался. Для публикации создайте пустой приватный репозиторий и укажите его URL в git remote add origin URL, затем git push -u origin main. При работе с ZIP без истории сначала выполните git init -b main, git add . и git commit -m "Backup lab". Из bundle можно сразу выполнить git clone orders-lab.bundle orders-lab.

## Пошаговое выполнение вместо demo

| Команда | Наблюдение |
|---|---|
| make setup | Узел kind, образ API, хранилище, BSL Available, локальный PV. До заполнения таблицы web не Ready. |
| make seed | Создаёт заново 1000 учебных заказов. Повторный запуск очищает таблицу! |
| make backup | Проверка SQL и API, ручной Backup и PodVolumeBackup, размер и журнал S3. |
| make schedule | Первое срабатывание по минутному cron, затем 02:00 UTC ежедневно, TTL 168 часов. |
| make delete-app | Сверяет базу с ручной копией, приостанавливает Schedule и удаляет orders. |
| make restore | Создаёт новый orders-dr с одним Secret, запускает Restore и полную проверку. |
| make verify | Повторяет SQL, HTTP и загрузку дампа во временную lab_dump_check. Эта БД зарезервирована сценарием. |
| make test-errors | Три S3-отказа, прерванный hook, повтор, изменение строки в отдельной копии. |
| make report | Собирает runs/report.md из всех steps.jsonl. Таблица обновляется и при ошибке. |

Используйте **отдельное окно** терминала для наблюдения. Команды выполняйте в корне проекта.

    export KUBECONFIG="$PWD/.state/config"
    kubectl get ns
    kubectl -n velero get backup,restore,schedule,backupstoragelocation
    kubectl -n velero get podvolumebackups,podvolumerestores
    kubectl -n orders port-forward svc/web 8080:8080

Откройте http://localhost:8080/ и /data. После восстановления замените orders на orders-dr. Копии лежат в s3://velero/backups/ и общем репозитории kopia/. Размер каталога Kopia общий для точек восстановления. Время restore включает запуск PostgreSQL, запрос сервиса и тест pg_restore. Состояние Completed обязательно, но недостаточно. В runs/<UTC>/ сохранены статусы JSON, describe, логи и длительности. Перед передачей удалите из журналов личные пути, адреса, токены и подписанные ссылки. Данные в .state/ и runs/ приватны. Файл .state/db и пароль .state/repo для реального DR необходимо отдельно поместить в менеджер секретов.

## Ошибки и повтор

1. При FAIL остановитесь, прочитайте console.log, JSON статуса, velero-controller.log и события kubectl -n <ns> get events --sort-by=.lastTimestamp. При ошибке S3 см. docs/vk-cloud.md. Не удаляйте источник вручную.
2. Если установка не завершилась до создания кластера, исправьте доступ и повторите setup. Если кластер создан и UID сохранён, для полного пересоздания учебного окружения используйте make cleanup, затем make demo. При отсутствующем UID проверьте kind get clusters и принадлежность кластера вручную. Не трогайте чужие кластеры.
3. При незавершённом Restore проверьте PVC, PodVolumeRestore, kubectl -n orders-dr describe pod db и kubectl -n velero logs ds/node-agent. Сохраните доказательства. После подтверждения, что orders-dr содержит только неудачную копию, удалите её через kubectl --kubeconfig=.state/config delete namespace orders-dr и повторите make restore. Не затирайте работающую базу. Для проверки плановой точки на чистой цели замените указатель .state/manual копией .state/scheduled, предварительно сохранив исходный указатель. Не делайте этого при активной операции.
4. После демонстрации расписание остаётся на паузе, так как источник удалён. Для регулярной работы оставьте источник и остановитесь после make schedule. Для защищённого orders-dr нужно отдельное расписание с includedNamespaces: [orders-dr].
5. **make cleanup уничтожает кластер, MinIO и все его локальные копии.** Использовать только после сохранения результатов. Секреты останутся в приватном .state-removed-*/ для ручной безопасной утилизации.

## Сценарий защиты

Покажите namespace и /data до удаления, два имени Backup и PVB, затем отсутствие orders. Откройте orders-dr и сравните SHA-256. Покажите pg_restore, три кода S3, ошибку прерванного Restore и успешный повтор. Завершите таблицей runs/report.md. Файл evidence/tests.log содержит также намеренную имитацию FAIL для чужого UID. Это тест защиты, не запуск удаления.
