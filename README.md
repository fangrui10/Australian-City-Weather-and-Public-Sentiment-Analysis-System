# Environment configuration

```bash
# clone git@gitlab.unimelb.edu.au:rfang3217/comp90024_team_55.git
sudo apt update -y

# Install jq
sudo apt install jq -y

# Config python environment using uv
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc

cd your_project

uv init
uv python pin 3.9
uv sync

sudo apt install -y build-essential libev-dev
uv add -r requirements.txt

uv sync


uv venv ccc_venv --python 3.12
source ccc_venv/bin/activate
# Install openstack client
uv pip install --python ccc_venv/bin/python \
  python-openstackclient \
  python-cinderclient \
  python-keystoneclient \
  python-magnumclient \
  python-neutronclient \
  python-novaclient \
  python-octaviaclient

# Install kubectl
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl

# Install helm
curl -fsSL -o get_helm.sh https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-4
chmod 700 get_helm.sh
./get_helm.sh


ssh -i .\.ssh\RuiFang.pem ubuntu@172.26.134.113
```

## Automated back-end tests

The `test/` folder contains automated pytest tests for the back-end source code.
These tests mock external services such as Reddit, the LLM endpoint, Redis, and
Elasticsearch, so they can be run locally without a live Kubernetes/Fission
deployment.

```bash
uv sync --dev
uv run pytest test -q
```

The current test suite covers Reddit harvesting and processing, Elasticsearch
bulk insertion handling, BOM weather parsing, weather-sentiment analytics, and
Redis enqueue behaviour.

```bash
30 passed
```

## Create Kubernetes Cluster

```bash
openstack coe cluster create\
  --cluster-template "kubernetes-v1.34.6-melbourne-qh2-uom-v1" \
  --node-count 3 \
  --master-count 1 \
  --master-flavor "uom.mse.2c9g"\
  --flavor "uom.mse.2c9g"\
  comp90024

# Healthy Check
openstack coe cluster show comp90024 --fit-width
```

## Config KubeCTL

```bash
# Create Config File
openstack coe cluster config comp90024
mv config ~/.kube/config # if it doesn't exist, use command to create: mkdir -p ~/.kube
chmod 600 ~/.kube/config

# Check if the configuration was successful
kubectl get nodes
```

## Create persistent storage to prevent data from being deleted

```bash
kubectl apply -f ../comp90024/installation/storage-class.yaml # Change to your own path

# Check if the configuration was successful
kubectl get storageclass
```

## Install ElasticSearch

```bash
helm repo add elastic https://helm.elastic.co
helm repo update
helm upgrade --install elastic-operator elastic/eck-operator\
  --namespace elastic\
  --create-namespace\
  --version "v3.2.0"

# Check
kubectl get pods -n elastic --watch

# Apply Elastic Search
kubectl apply -f ./installation/elasticsearch.yaml

# Check
kubectl get pods -n elastic --watch

# Set Password
kubectl -n elastic create secret generic elasticsearch-es-elastic-user\
  --from-literal=elastic='elastic'\
  --dry-run=client -o yaml\
  | kubectl apply -f -
```

## Install Kibana

Kibana is a frontend that shows what's in ElasticSearch database.

```bash
# Install
kubectl apply -f ./installation/kibana.yaml

# Check
kubectl get pods -n elastic --watch
kubectl get service -n elastic
```

## Deploy Fission

```bash
export FISSION_VERSION='1.22.0'
kubectl create -k "github.com/fission/fission/crds/v1?ref=v${FISSION_VERSION}"
helm repo add fission-charts "https://fission.github.io/fission-charts/"
helm repo update
helm upgrade fission fission-charts/fission-all --install\
  --version ${FISSION_VERSION}\
  --namespace fission \
  --create-namespace\
  --set routerServiceType='ClusterIP'\
  --set persistence.storageClass='perfretain'
 
# Check
kubectl get pods -n fission --watch
```

## Install Fission Client

```bash
# Install
OS=$(uname -s | tr '[:upper:]' '[:lower:]')
curl -L https://github.com/fission/fission/releases/download/v${FISSION_VERSION}/fission-v${FISSION_VERSION}-${OS}-amd64 -o /tmp/fission\
   && chmod +x /tmp/fission && sudo mv /tmp/fission /usr/local/bin/

# Check
fission check
```



# Environment Validation

```bash
# Create an env and a function to test if fission works well
(
  cd fission
  fission env create --name python --image fission/python-env --builder fission/python-builder
  fission function create --name health --env python --code ./functions/health.py
  fission function test --name health | jq '.'
)

# If unable to authenticate, try run below command first
(cd fission;  fission function update --name health --code ./functions/health.py;  fission function test --name health | jq '.')

# Delete function and env just created
fission function delete --name health
fission env delete --name python

```

## Check ElasticSearch by kibana

```bash
kubectl port-forward service/kibana-kb-http  -n elastic 5601:5601

https://localhost:5601/
```

## Open a shell in nodes or pods

```bash
kubectl get nodes
# Shell on a node
kubectl debug node/comp90024-r5f2ddbvegvd-default-worker-nq8jj-c498s -it --image=busybox --profile=general

# Shell on ElasticSearch pods
kubectl exec elasticsearch-es-default-0 -it --namespace elastic -- /bin/bash
```



```bash
cd /mnt/d/Study/UniMelbSubjects/CCC_RE/Assignment2/comp90024_team_55
source ./ccc_venv/bin/activate
```

# Development Record

## Port-Forward

```bash
# Fission
kubectl port-forward service/router -n fission 9090:80

# Elastic Search
kubectl port-forward service/elasticsearch-es-http -n elastic 9200:9200

# Kibana
kubectl port-forward service/kibana-kb-http  -n elastic 5601:5601

# Redis
kubectl port-forward service/redis-insight -n redis 5540:5540
```





## Fission

```bash
# Apply config map
kubectl apply -f ./backend/fission/specs/shared-data.yaml

# Create Data Workflow Functions
(
	cd backend/fission
	fission function create --spec --name reddit-harvester --env python39x --code ./functions/reddit_harvester.py --configmap shared-data --entrypoint "reddit_harvester.main" --fntimeout 600000 \
	
	fission function create --spec \
      --name reddit-processor \
      --env python39x \
      --code ./functions/reddit_processor.py \
      --configmap shared-data \
      --fntimeout 600 \
      --entrypoint "reddit_processor.main" \
      
	fission function create --spec --name reddit-add --env python39x --code ./functions/reddit_add.py --configmap shared-data --entrypoint "reddit_add.main" --fntimeout 300
)
fission spec apply --specdir backend/fission/specs --wait

# Create triggers
(
	cd backend/fission

    fission mqtrigger create --spec \
      --name reddit-processing \
      --function reddit-processor \
      --mqtype redis \
      --mqtkind keda \
      --topic reddit_raw \
      --resptopic reddit_processed \
      --errortopic reddit_errors \
      --minreplicacount 0 \
      --maxreplicacount 4 \
      --maxretries 3 \
      --metadata "address=redis-headless.redis.svc.cluster.local:6379" \
      --metadata "listName=reddit_raw" \
      --metadata "listLength=2"

    fission mqtrigger create --spec \
      --name reddit-add-to-es \
      --function reddit-add \
      --mqtype redis \
      --mqtkind keda \
      --topic reddit_processed \
      --errortopic reddit_errors \
      --maxretries 3 \
      --metadata "address=redis-headless.redis.svc.cluster.local:6379" \
      --metadata "listName=reddit_processed" \
      --metadata "listLength=10"
)
fission spec apply --specdir backend/fission/specs --wait
fission function update --name reddit-harvester --fntimeout 600000
fission function test --name reddit-harvester --timeout 600000s

(
	cd backend/fission
    fission timetrigger create --spec \
          --name reddit-harvester \
          --function reddit-harvester \
          --cron '@every 10m'
)
fission spec apply --specdir backend/fission/specs --wait

# Weather Harvester Function
# Create Function
(
  cd backend/fission

  fission function create --spec \
    --name history-weather-harvester \
    --env python39x \
    --src ./functions/history_weather_harvester.py \
    --src ./functions/weather_harvester_comm.py \
    --entrypoint "history_weather_harvester.main" \
    --configmap shared-data

  fission function create --spec \
    --name realtime-weather-harvester \
    --env python39x \
    --src ./functions/realtime_weather_harvester.py \
    --src ./functions/weather_harvester_comm.py \
    --entrypoint "realtime_weather_harvester.main" \
    --configmap shared-data
)

# Create Trigger
(
	cd backend/fission
	fission timetrigger create --spec \
        --name realtime-weather-daily \
        --function realtime-weather-harvester \
        --cron "0 22 * * *"
)

# Increase timeout time, run history weather harvester
fission function update --name history-weather-harvester --fntimeout 600
fission function test --name history-weather-harvester --timeout 600s

fission spec apply --specdir backend/fission/specs --wait

# Elastic Search Query Function
# Create Function
(
	cd backend/fission
	fission function create --spec \
		--name get-sentiments \
         --env python39x \
         --code ./functions/get_sentiments.py \
         --entrypoint "get_sentiments.main" \
         --configmap shared-data
)

# Add HTTPTrigger
(
	cd backend/fission
	fission route create --spec \
		--url /elasticsearch/reddit_test/sentiments \
		--function get-sentiments \
         --method GET \
		--name get-sentiments
)



# Apply spec to cloud cluster
fission spec apply --specdir backend/fission/specs --wait

# Print log
fission function log -f --name reddit-harvester
```



## Elastic Search

```bash
# Create Social Media Data Index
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
  
# Create Weather index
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
```