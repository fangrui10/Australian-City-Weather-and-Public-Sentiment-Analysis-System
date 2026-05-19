curl -XPUT -k 'https://127.0.0.1:9200/city_weather' \
  --header 'Content-Type: application/json' \
  --data '{
    "settings": {
      "index": {
        "number_of_shards": 3,
        "number_of_replicas": 1
      }
    },
    "mappings": {
      "dynamic": "strict",
      "properties": {
        "city":               { "type": "keyword" },
        "product_id":         { "type": "keyword" },
        "date":               { "type": "date", "format": "yyyy-MM-dd" },

        "min_temp_c":         { "type": "float"   },
        "max_temp_c":         { "type": "float"   },
        "rainfall_mm":        { "type": "float"   },
        "evaporation_mm":     { "type": "float"   },
        "sunshine_hours":     { "type": "float"   },

        "gust_dir":           { "type": "keyword" },
        "gust_speed_kmh":     { "type": "integer" },
        "gust_time":          { "type": "keyword" },

        "temp_9am_c":         { "type": "float"   },
        "rh_9am_pct":         { "type": "integer" },
        "cloud_9am_oktas":    { "type": "integer" },
        "wind_dir_9am":       { "type": "keyword" },
        "wind_speed_9am_kmh": { "type": "integer" },
        "pressure_9am_hpa":   { "type": "float"   },

        "temp_3pm_c":         { "type": "float"   },
        "rh_3pm_pct":         { "type": "integer" },
        "cloud_3pm_oktas":    { "type": "integer" },
        "wind_dir_3pm":       { "type": "keyword" },
        "wind_speed_3pm_kmh": { "type": "integer" },
        "pressure_3pm_hpa":   { "type": "float"   },

        "source":             { "type": "keyword" },
        "ingested_at":        { "type": "date"    }
      }
    }
  }' \
  --user 'elastic:elastic' | jq '.'