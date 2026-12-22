# Дополнительная точка хранения VK Cloud

Это отдельная проверка из существующего кластера после make seed, до удаления. Основной сценарий использует локальный MinIO. В проекте VK Cloud создайте приватный бакет, выделите отдельную пару S3-ключей, ограничьте права по infra/policy.json, заменив имя бакета. Проверьте endpoint и регион в кабинете. Пример московского адреса — https://hb.ru-msk.vkcloud-storage.ru. Используйте TLS с проверкой сертификата. Сверьте поддержку выбранного класса хранения и сроков удаления с TTL Velero.

Создайте вне репозитория файл ~/.config/orders-vk с правами 0600 через менеджер секретов. Формат файла AWS credentials — секция [default], поля aws_access_key_id и aws_secret_access_key. Не вводите значения в историю оболочки. Отключите трассировку и запись экрана на время настройки.

    export KUBECONFIG="$PWD/.state/config"
    export BUCKET='имя-вашего-бакета'
    export REGION='ru-msk'
    export ENDPOINT='https://hb.ru-msk.vkcloud-storage.ru'
    kubectl -n velero create secret generic vk-s3 --from-file=cloud="$HOME/.config/orders-vk"
    velero backup-location create vk --provider aws --bucket "$BUCKET" \
      --credential=vk-s3=cloud --config "region=$REGION,s3ForcePathStyle=true,s3Url=$ENDPOINT"
    velero backup-location get

Дождитесь Available. Выполните независимую проверку.

    velero backup create vk-probe --storage-location vk --include-namespaces orders \
      --exclude-resources secrets,persistentvolumes,events --snapshot-volumes=false --wait
    velero backup describe vk-probe --details
    kubectl -n velero get podvolumebackups -l velero.io/backup-name=vk-probe

Для пробного восстановления в orders-vk в корне проекта выполните команды ниже. Не переносите в него прикладной трафик. Вызов verify сверяет данные с эталоном ручного запуска, поэтому заранее выполните make backup на тех же заказах.

    python3 -c 'from scripts.lab import namespace; namespace("orders-vk","restore")'
    velero restore create vk-check --from-backup vk-probe --namespace-mappings orders:orders-vk --wait
    velero restore describe vk-check --details
    kubectl -n velero get podvolumerestores -l velero.io/restore-name=vk-check
    kubectl -n orders-vk wait pod/db --for=condition=Ready --timeout=300s
    python3 -c 'from scripts.lab import verify; verify("orders-vk")'

Если S3 возвращает AccessDenied, проверьте политику бакета и разрешения ListBucket, GetObject, PutObject и multipart. При NoSuchBucket сверьте endpoint, проект и имя. При InvalidAccessKeyId или SignatureDoesNotMatch проверьте идентификатор, секрет, регион подписи и часы узла. Ротируйте ключи через Secret. При сетевой ошибке проверьте DNS и исходящий HTTPS. Не отключайте TLS. Проверка BSL не гарантирует запись и чтение всего репозитория. Подтвердите результат восстановлением.

В другом кластере понадобятся исходный пароль репозитория Kopia до первого обращения к данным, S3-ключи, прикладные секреты, совместимый StorageClass и образ lab-api:1. Защитите их независимо от бакета. MinIO внутри kind не защищает от удаления всего кластера.

Справка — [VK Tech](https://habr.com/ru/companies/vktech/articles/954584/), [AWS plugin](https://github.com/velero-io/velero-plugin-for-aws), [Velero locations](https://velero.io/docs/v1.17/locations/).
