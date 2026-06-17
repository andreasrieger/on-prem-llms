import os
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage
from langchain_ollama import OllamaEmbeddings, ChatOllama
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams
from mypackage import finder, splitter, userinput
from langchain.tools import tool
from langchain.agents import create_agent
from uuid import uuid4

PDF_PATH = os.path.join(
    finder.get_git_root(), "data", "20200101-NeurIPS-Language_Models_are_few_shot_learners.pdf"
)


def _load_documents(pdf_path: str) -> list[Document]:
    pages = finder.get_pdf_contents(pdf_path)
    source = os.path.basename(pdf_path)
    docs = []
    for page_num, page_text in enumerate(pages, start=1):
        chunks = splitter.get_chunks_from_text(page_text)
        for chunk_num, chunk in enumerate(chunks):
            docs.append(Document(
                page_content=chunk,
                metadata={"source": source, "page_num": page_num, "chunk_num": chunk_num},
            ))
    return docs


def store_vectors_in_qdrant(documents: list[Document]) -> QdrantVectorStore:
    collection_name = "documents_collection"
    embeddings = OllamaEmbeddings(model="nomic-embed-text", validate_model_on_init=True)

    client: QdrantClient = QdrantClient(":memory:")
    client.create_collection(
        collection_name=collection_name,
        vectors_config=VectorParams(size=768, distance=Distance.COSINE),
    )

    vector_store = QdrantVectorStore(
        client=client,
        collection_name=collection_name,
        embedding=embeddings,
    )

    uuids = [str(uuid4()) for _ in range(len(documents))]
    vector_store.add_documents(documents=documents, ids=uuids)

    return vector_store


def main():
    """
    Initialize and run the RAG (Retrieval-Augmented Generation) agent.

    Loads the seed PDF, chunks it, embeds into an in-memory Qdrant store,
    then runs an interactive chat loop backed by a LangChain retrieval agent.
    """
    print("Starting RAG agent...")

    documents = _load_documents(PDF_PATH)
    vector_store = store_vectors_in_qdrant(documents)

    @tool(response_format="content_and_artifact")
    def retrieve_context(query: str):
        """Retrieve information to help answer a query."""
        retrieved_docs = vector_store.similarity_search(query, k=2)
        serialized = "\n\n".join(
            f"Source: {doc.metadata}\nContent: {doc.page_content}"
            for doc in retrieved_docs
        )
        return serialized, retrieved_docs

    model = ChatOllama(
        model="ministral-3",
        validate_model_on_init=True,
        temperature=0.0,
    )

    agent = create_agent(model, [retrieve_context], system_prompt=(
        "You have access to a tool that retrieves context from a document. "
        "Use the tool to help answer user queries and refer to a part and a page "
        "in the document when answering."
    ))

    exit_conditions = (":q", "quit", "exit")
    while True:
        user_query = userinput.get_user_input(
            "Post your question! (Or quit with ':q')",
            default="What is the document about?",
        )
        if user_query in exit_conditions:
            break
        agent_input = {"messages": [HumanMessage(content=user_query)]}
        for event in agent.stream(agent_input, stream_mode="values"):  # type: ignore[arg-type]
            event["messages"][-1].pretty_print()


if __name__ == "__main__":
    main()
