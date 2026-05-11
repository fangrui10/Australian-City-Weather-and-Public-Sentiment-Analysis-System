import pandas as pd
from elasticsearch8 import Elasticsearch
from bertopic import BERTopic
from sentence_transformers import SentenceTransformer
from sklearn.feature_extraction.text import CountVectorizer

ES_URL = "https://127.0.0.1:9200"
ES_USER = "elastic"
ES_PASSWORD = "elastic"
INDEX_NAME = "reddit_data"

OUTPUT_CSV = "./data/reddit_posts.csv"
OUTPUT_TOPIC_CSV = "./data/reddit_posts_with_topics.csv"

es = Elasticsearch(
    ES_URL,
    basic_auth=(ES_USER, ES_PASSWORD),
    verify_certs=False
)

query = {
    "_source": [
        "id",
        "source",
        "city",
        "title",
        "body",
        "tags",
        "sentiment",
        "topics",
        "created_at",
        "ingested_at"
    ],
    "query": {
        "match_all": {}
    }
}

records = []

resp = es.search(
    index=INDEX_NAME,
    body=query,
    scroll="2m",
    size=1000
)

scroll_id = resp["_scroll_id"]
hits = resp["hits"]["hits"]

while hits:
    for hit in hits:
        source = hit["_source"]
        records.append(source)

    resp = es.scroll(
        scroll_id=scroll_id,
        scroll="2m"
    )
    scroll_id = resp["_scroll_id"]
    hits = resp["hits"]["hits"]

es.clear_scroll(scroll_id=scroll_id)

df = pd.DataFrame(records)

df["title"] = df["title"].fillna("")
df["body"] = df["body"].fillna("")
df["text"] = (df["title"] + ". " + df["body"]).str.strip()

df = df[df["text"].str.len() > 20].copy()

df.to_csv(OUTPUT_CSV, index=False)
print(f"Saved raw data to {OUTPUT_CSV}, rows: {len(df)}")

posts = df["text"].tolist()

embedding_model = SentenceTransformer(
    "all-MiniLM-L6-v2"
)

vectorizer_model = CountVectorizer(
    stop_words="english",
    min_df=5,
    max_df=0.8
)

topic_model = BERTopic(
    embedding_model=embedding_model,
    vectorizer_model=vectorizer_model,
    nr_topics=15,
    verbose=True
)

topics, probs = topic_model.fit_transform(posts)

df["bertopic_topic"] = topics
df["bertopic_prob"] = probs

topic_info = topic_model.get_topic_info()
print(topic_info)

df.to_csv(OUTPUT_TOPIC_CSV, index=False)
topic_info.to_csv("./data/bertopic_topic_info.csv", index=False)

topic_model.save("./models/bertopic_reddit_model", serialization="pickle")

print(f"Saved topic results to {OUTPUT_TOPIC_CSV}")
print("Saved topic info to bertopic_topic_info.csv")
print("Saved model to ./data/bertopic_reddit_model")