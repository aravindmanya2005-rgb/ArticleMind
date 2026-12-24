
import os
from pathlib import Path

import chromadb
import pandas as pd
import streamlit as st

from sentence_transformers import SentenceTransformer
from langchain_groq import ChatGroq


# ==========================================
# CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent
CSV_PATH = BASE_DIR / "data" / "articles_with_urls.csv"

EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
GROQ_MODEL = "openai/gpt-oss-20b"


# ==========================================
# GROQ API KEY
# ==========================================

def get_groq_api_key():

    api_key = os.getenv("GROQ_API_KEY")

    if not api_key:
        try:
            api_key = st.secrets.get("GROQ_API_KEY")
        except Exception:
            api_key = None

    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing. Configure it "
            "in Streamlit Secrets."
        )

    return api_key


# ==========================================
# INITIALIZE GROQ LLM
# ==========================================

@st.cache_resource
def load_llm():

    api_key = get_groq_api_key()

    return ChatGroq(
        model=GROQ_MODEL,
        api_key=api_key,
        temperature=0.2,
        max_retries=2
    )


# ==========================================
# LOAD ARTICLE DATA
# ==========================================

@st.cache_data
def load_articles():

    if not CSV_PATH.exists():
        raise FileNotFoundError(
            f"Article dataset not found: {CSV_PATH}"
        )

    df = pd.read_csv(CSV_PATH)

    df.columns = df.columns.str.strip().str.lower()

    required = ["title", "description", "article_url"]

    for column in required:
        if column not in df.columns:
            raise ValueError(
                f"Missing CSV column: {column}"
            )

    df = df.fillna("")

    return df


# ==========================================
# CREATE CLOUD VECTOR DATABASE
# ==========================================

@st.cache_resource(show_spinner="Preparing ArticleMind search index...")
def load_search_resources():

    df = load_articles()

    if df.empty:
        raise ValueError(
            "The article dataset is empty."
        )

    model = SentenceTransformer(EMBEDDING_MODEL)

    client = chromadb.EphemeralClient()

    collection = client.create_collection(
        name="articlemind_cloud",
        metadata={"hnsw:space": "cosine"}
    )

    documents = []
    metadatas = []
    ids = []

    for index, row in df.iterrows():

        title = str(row["title"]).strip()
        description = str(row["description"]).strip()

        document = (
            f"Title: {title}\n"
            f"Article: {description}"
        )

        documents.append(document)

        metadatas.append({
            "title": title,
            "article_url": str(row["article_url"])
        })

        ids.append(str(index))

    embeddings = model.encode(
        documents,
        show_progress_bar=False,
        convert_to_numpy=True
    ).tolist()

    collection.add(
        ids=ids,
        documents=documents,
        embeddings=embeddings,
        metadatas=metadatas
    )

    return model, collection


# ==========================================
# SEMANTIC ARTICLE SEARCH
# ==========================================

def search_articles(query, top_k=5):

    if not query or not query.strip():
        return []

    model, collection = load_search_resources()

    total_articles = collection.count()

    if total_articles == 0:
        return []

    query_embedding = model.encode(
        query,
        convert_to_numpy=True
    ).tolist()

    results = collection.query(
        query_embeddings=[query_embedding],
        n_results=min(top_k, total_articles),
        include=["documents", "metadatas"]
    )

    articles = []

    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]

    for document, metadata in zip(documents, metadatas):

        metadata = metadata or {}

        articles.append({
            "document": document,
            "title": metadata.get(
                "title",
                "Research Article"
            ),
            "article_url": metadata.get(
                "article_url",
                ""
            )
        })

    return articles


# ==========================================
# AI QUESTION ANSWERING
# ==========================================

def generate_answer(question, documents):

    if not documents:
        return "No relevant articles were found."

    article_texts = []

    for item in documents:

        if isinstance(item, dict):
            article_texts.append(
                item.get("document", "")
            )
        else:
            article_texts.append(str(item))

    context = "\n\n".join(article_texts)

    prompt = f"""
You are ArticleMind, an AI research assistant.

Answer the user's question using ONLY the
provided research article content.

If the answer is not available in the articles,
clearly say that the provided articles do not
contain enough information.

RESEARCH ARTICLES:
{context}

USER QUESTION:
{question}

Provide a clear, concise and accurate answer.
"""

    response = load_llm().invoke(prompt)

    return response.content


# ==========================================
# ARTICLE SUMMARIZATION
# ==========================================

def summarize_article(title, description):

    prompt = f"""
You are ArticleMind, an AI research assistant.

Summarize the following research article.

TITLE:
{title}

ARTICLE DESCRIPTION:
{description}

Provide:
1. Main topic
2. Important findings
3. A concise summary in simple language.

Do not invent information.
"""

    response = load_llm().invoke(prompt)

    return response.content
