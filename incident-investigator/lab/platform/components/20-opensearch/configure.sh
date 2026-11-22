#!/usr/bin/env bash
# Run inside the OpenSearch pod to configure users, roles, and the log index template.
set -euo pipefail

api() {
    curl --silent --show-error --fail --insecure \
        --connect-timeout 5 --max-time 30 \
        --retry 12 --retry-delay 5 --retry-connrefused \
        --user "admin:${OPENSEARCH_INITIAL_ADMIN_PASSWORD}" \
        -H 'Content-Type: application/json' \
        -X PUT "https://localhost:9200/$1" --data-binary @- > /dev/null
}

api _plugins/_security/api/roles/lab_log_writer <<'JSON'
{
  "cluster_permissions": ["indices:data/write/bulk*"],
  "index_permissions": [{
    "index_patterns": ["lab-logs-*"],
    "allowed_actions": ["create_index", "index"]
  }]
}
JSON

dashboards_password="$(cat /run/lab/dashboards-server/password)"
printf '[{"op":"add","path":"/password","value":"%s"}]' "$dashboards_password" |
    curl --silent --show-error --fail --insecure \
        --connect-timeout 5 --max-time 30 --retry 12 --retry-delay 5 --retry-connrefused \
        --cert /usr/share/opensearch/config/kirk.pem --key /usr/share/opensearch/config/kirk-key.pem \
        -H 'Content-Type: application/json' -X PATCH \
        https://localhost:9200/_plugins/_security/api/internalusers/kibanaserver \
        --data-binary @- > /dev/null

api _plugins/_security/api/roles/lab_log_reader <<'JSON'
{
  "cluster_permissions": ["cluster_monitor"],
  "index_permissions": [{
    "index_patterns": ["lab-logs-*"],
    "allowed_actions": ["read", "indices_monitor"]
  }]
}
JSON

writer_password="$(cat /run/lab/log-writer/password)"
reader_password="$(cat /run/lab/log-reader/password)"
printf '{"password":"%s","backend_roles":[]}' "$writer_password" |
    api _plugins/_security/api/internalusers/lab_log_writer
printf '{"password":"%s","backend_roles":[]}' "$reader_password" |
    api _plugins/_security/api/internalusers/lab_log_reader
printf '{"users":["lab_log_writer"]}' |
    api _plugins/_security/api/rolesmapping/lab_log_writer
printf '{"users":["lab_log_reader"]}' |
    api _plugins/_security/api/rolesmapping/lab_log_reader

api _index_template/lab-logs <<'JSON'
{
  "index_patterns": ["lab-logs-*"],
  "template": {
    "settings": {"number_of_shards": 1, "number_of_replicas": 0},
    "mappings": {
      "properties": {
        "@timestamp": {"type": "date"},
        "log": {"type": "text"},
        "kubernetes": {
          "properties": {
            "namespace_name": {"type": "keyword"},
            "pod_name": {"type": "keyword"},
            "container_name": {"type": "keyword"}
          }
        }
      }
    }
  }
}
JSON
