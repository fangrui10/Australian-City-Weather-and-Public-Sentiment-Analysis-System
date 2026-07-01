# Australian City Weather and Public Sentiment Analysis System Based on Large Models

This repository contains the source code for COMP90024 Assignment 2, a big data analytics application that studies how Australian city weather relates to Reddit topic sentiment.

The codebase includes Reddit harvesting logic, LLM-based topic/sentiment classification, Bureau of Meteorology weather parsing, Elasticsearch indexing helpers, analytics functions, automated tests, and a Jupyter Notebook client for visualisation.

This README focuses on the steps needed after cloning the repository: local setup, local testing, connecting to the already deployed services, and running the Jupyter Notebook client. Cloud cluster creation and service deployment operations are intentionally not included here.

## Local Environment Configuration

### 1. Install System Packages

On Ubuntu/WSL, install the local build tools used by Python dependencies:

```bash
sudo apt update -y
sudo apt install -y build-essential libev-dev jq
```

### 2. Install `uv`

The project uses `uv` to manage the Python environment and dependencies.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
source ~/.bashrc
```

### 3. Create The Python Environment

The project targets Python 3.9, as defined in `pyproject.toml`.

```bash
cd /path/to/comp90024_team_55

uv python pin 3.9
uv sync
```

This creates/synchronises the local virtual environment and installs both runtime dependencies and test dependencies.

### 4. Alternative Setup Without `uv`

If `uv` is unavailable, use a normal Python 3.9 virtual environment:

```bash
cd /path/to/comp90024_team_55

python3.9 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 5. Configure Access To Existing Services

The notebook and local index helper scripts call services through local ports. To expose those ports, install `kubectl` locally and configure it with the provided kubeconfig file.

```bash
# Install kubectl if it is not already installed.
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl

# Configure kubectl with the kubeconfig file from this repository.
mkdir -p ~/.kube
cp config.55.yaml ~/.kube/config
chmod 600 ~/.kube/config


# Check whether the existing cluster is reachable.
kubectl get nodes
```

Open the required port-forward sessions before running the notebook or Elasticsearch index scripts. Keep these commands running in separate terminal tabs.

```bash
# Fission router for analytics APIs used by the notebook.
kubectl port-forward service/router -n fission 9090:80

# Elasticsearch for local index creation and direct checks.
kubectl port-forward service/elasticsearch-es-http -n elastic 9200:9200

# Kibana web UI, optional for inspecting Elasticsearch data.
kubectl port-forward service/kibana-kb-http -n elastic 5601:5601

# Redis Insight, optional for inspecting queue data.
kubectl port-forward service/redis-insight -n redis 5540:5540
```

## Local Testing

The automated test suite is in `test/`. The tests mock external services such as Reddit, Redis, Elasticsearch, the BOM weather endpoint, and the LLM API, so they can run locally without a live cloud deployment.

```bash
uv run pytest test -q
```

Expected result for the current repository:

```text
30 passed
```

The tests cover:

- Reddit harvesting, pagination, checkpointing, and enqueue behaviour.
- LLM classification parsing, retry fallback, and duplicate filtering.
- Elasticsearch bulk insertion handling for Reddit documents.
- BOM weather CSV parsing and weather document upsert payloads.
- Weather/sentiment analytics aggregation and query validation.
- Redis enqueue routing.

## Local Client Usage

The client is `frontend/frontend.ipynb`. It is a Jupyter Notebook used to call analytics REST APIs and visualise the returned JSON data.

Install the local Jupyter kernel:

```bash
uv run python -m ipykernel install --user --name comp90024-team-55
```

Open the notebook:

```bash
uv run jupyter notebook frontend/frontend.ipynb
```

In Jupyter, select the `comp90024-team-55` kernel and run the notebook cells from top to bottom.

The notebook currently expects analytics APIs to be reachable from the local machine, for example:

```text
http://127.0.0.1:9090/analytics/weather-topic-sensitivity
http://127.0.0.1:9090/analytics/weather-city-sensitivity
http://127.0.0.1:9090/analytics/weather-deep-dive
```

If the API base URL is different in your environment, update the API constants in `frontend/frontend.ipynb` before running the cells.

The notebook visualises:

- Weather-topic sensitivity by city, weather metric, topic, and sentiment.
- City-level correlation between weather conditions and overall sentiment.
- Deep-dive comparisons between normal and extreme weather days.

## Local Elasticsearch Index Helpers

The `database/` folder contains helper scripts for creating the Elasticsearch indexes used by the application:

- `database/create_ES_index_reddit.sh`: creates the `reddit_data` index for processed Reddit posts.
- `database/create_ES_index_weather.sh`: creates the `city_weather` index for Bureau of Meteorology weather records.

These scripts assume Elasticsearch is reachable at `https://127.0.0.1:9200` with username/password `elastic:elastic`. If your local Elasticsearch address or credentials differ, edit the script before running it.

```bash
bash database/create_ES_index_reddit.sh
bash database/create_ES_index_weather.sh
```

## Project Structure

```text
.
├── README.md
├── README.md.bkup
├── pyproject.toml
├── uv.lock
├── requirements.txt
├── .gitlab-ci.yml
├── config
├── backend/
│   ├── fission/
│   │   ├── functions/
│   │   └── specs/
│   ├── python39x/
│   └── vllm/
│
├── frontend/
│   └── frontend.ipynb
├── database/
│   ├── create_ES_index_reddit.sh
│   └── create_ES_index_weather.sh
├── data/
└── test/
```

## File And Folder Description

### Repository Root

- `README.md`: local setup, testing, client usage, and project structure documentation.
- `README.md.bkup`: backup of the previous README content.
- `pyproject.toml`: Python project metadata and dependencies for `uv`.
- `uv.lock`: locked dependency versions generated by `uv`.
- `requirements.txt`: dependency list used by the custom Python runtime and fallback local setup.
- `.gitlab-ci.yml`: GitLab CI configuration that runs the pytest suite automatically for validation.
- `config`: kubeconfig file used by `kubectl` to connect to the existing deployed services.
- `.gitignore`: ignores generated Python cache files and local virtual environments.

### `frontend/`

- `frontend/frontend.ipynb`: Jupyter Notebook client. It calls analytics REST APIs, loads JSON responses, and produces visualisations for the weather and Reddit sentiment scenarios.

### `backend/fission/functions/`

- `reddit_harvester.py`: harvests submissions from Australian city subreddits through Arctic Shift, normalises Reddit records, and prepares raw documents for the queue workflow.
- `reddit_processor.py`: classifies Reddit posts into topic and sentiment labels with the configured LLM endpoint, handles LLM fallback, filters duplicates, and prepares processed documents.
- `reddit_add.py`: inserts processed Reddit documents into the `reddit_data` Elasticsearch index using the bulk API.
- `enqueue.py`: generic Redis queue producer for JSON payloads.
- `weather_harvester_comm.py`: shared BOM weather parsing, cleaning, fetching, and Elasticsearch upsert utilities.
- `history_weather_harvester.py`: historical BOM weather harvester for configured Australian capital cities.
- `realtime_weather_harvester.py`: daily BOM weather harvester for ongoing observations.
- `weather_city_sensitivity.py`: analytics function for city-level correlation between weather factors and sentiment.
- `weather_topic_sensitivity.py`: analytics function for topic-level sentiment by weather range.
- `weather_deep_dive_analysis.py`: analytics function for comparing normal and extreme weather days.
- `demo_harvester.py`, `demo_processor.py`, `demo_add.py`: demonstration files from the earlier queue workflow prototype.

### `backend/fission/specs/`

This folder stores deployment specifications for the Fission functions. They are useful for understanding the intended runtime wiring, function names, routes, timers, and queue triggers, but local setup does not require running these specs.

- `env-python39x.yaml`: custom Python 3.9 runtime environment specification.
- `shared-data.yaml`: configuration values for Elasticsearch and the LLM endpoint.
- `function-*.yaml`: function/package specifications.
- `route-*.yaml`: HTTP route specifications for analytics endpoints.
- `mqtrigger-*.yaml`: queue trigger specifications for the Reddit processing pipeline.
- `timetrigger-*.yaml`: scheduled trigger specifications for Reddit and weather harvesters.
- `fission-deployment-config.yaml`: deployment metadata.
- `.specignore`: files ignored during spec packaging.
- `README`: generated notes for Fission specs.

### `backend/python39x/`

This folder is the environment used in fission.

- `Dockerfile`: custom Python 3.9 runtime image definition.
- `requirements.txt`: packages installed into the custom runtime image.
- `server.py`, `flask_sockets.py`, `socket_tracker.py`: runtime support files for the custom function environment.

### `backend/vllm/`

- `vllm_deploy.sh`: script for launching the OpenAI-compatible vLLM server used by `reddit_processor.py`. It is deployed in a separate GPU server.  It shows the model server settings expected by the classifier.

### `database/`

This folder contains elastic search commands that need to be run from the command line. More elastic search queries are in fission functions code.

- `create_ES_index_reddit.sh`: creates the `reddit_data` Elasticsearch mapping.
- `create_ES_index_weather.sh`: creates the `city_weather` Elasticsearch mapping.

### `data/`

This folder contains sample data available for review

- `reddit_test.json`: sample Reddit data.
- `melbourne_IDCJDW3033_202604.csv`: sample BOM weather CSV data.
- `bertopic_topic_info.csv`: BERTopic topic summary output.
- `llm_classification_results.jsonl`: saved LLM classification experiment results.
- `llm_classification_summary.json`: summary metrics from LLM classification experiments.

### `test/`

- `conftest.py`: pytest setup that adds Fission function modules to the Python path and creates a Flask test app.
- `test_reddit_harvester.py`: tests Reddit harvesting, normalisation, pagination, checkpointing, and enqueue behaviour.
- `test_reddit_processor.py`: tests LLM classification parsing, fallback behaviour, and duplicate filtering.
- `test_reddit_add.py`: tests Elasticsearch bulk insertion, duplicate handling, empty batches, and missing IDs.
- `test_weather_harvester.py`: tests BOM CSV parsing and weather Elasticsearch upsert payloads.
- `test_weather_analysis.py`: tests city, topic, and deep-dive weather/sentiment analytics.
- `test_enqueue.py`: tests Redis enqueue routing.

## Notes And Limitations

- Local tests do not require live Reddit, Redis, Elasticsearch, BOM, or LLM services because those dependencies are mocked.
- Running the notebook requires the Fission router port-forward on `127.0.0.1:9090`.
- If LLM access fails during real processing, `reddit_processor.py` retries and then falls back to `topic=other` and `sentiment=other`.
- Weather/sentiment analytics only include days where both Reddit sentiment data and BOM weather data are available for the same city.

