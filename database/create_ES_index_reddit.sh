curl -XPUT -k 'https://127.0.0.1:9200/reddit_data' \
  --header 'Content-Type: application/json' \
  --data '{
    "settings": {
      "index": {
        "number_of_shards": 3,
        "number_of_replicas": 1
      },
      "analysis": {
        "analyzer": {
          "default": {
            "type": "standard"
          }
        }
      }
    },
    "mappings": {
      "dynamic": "strict",
      "properties": {
        "id": {
          "type": "keyword"
        },
        "source": {
          "type": "keyword"
        },
        "city": {
          "type": "keyword"
        },
        "title": {
          "type": "text",
          "fields": {
            "keyword": { "type": "keyword", "ignore_above": 256 }
          }
        },
        "body": {
          "type": "text"
        },
        "tags": {
          "type": "keyword"
        },
        "sentiment": {
          "type": "keyword"
        },
        "topic": {
          "type": "keyword"
        },
        "created_at": {
          "type": "date"
        },
        "ingested_at": {
          "type": "date"
        }
      }
    }
  }' \
  --user 'elastic:elastic' | jq '.'