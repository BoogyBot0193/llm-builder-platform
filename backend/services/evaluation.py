from backend.config import get_settings
from backend.models.schemas import EvalResult

settings = get_settings()

# Heavy RAGAS / LangChain deps are imported lazily inside the functions below so
# that importing this module (and therefore the whole FastAPI app) never depends
# on the ragas stack being import-compatible. RAGAS eval is an optional feature:
# if that stack is broken or missing, only /eval/run fails — the rest of the API,
# and the entire test suite, still loads.
_ragas_llm = None
_ragas_embeddings = None


def _get_ragas_components():
    """Build and cache the RAGAS LLM judge + embeddings on first use."""
    global _ragas_llm, _ragas_embeddings
    if _ragas_llm is None or _ragas_embeddings is None:
        from ragas.llms import LangchainLLMWrapper
        from ragas.embeddings import LangchainEmbeddingsWrapper
        from langchain_groq import ChatGroq
        from langchain_community.embeddings import HuggingFaceEmbeddings

        _ragas_llm = LangchainLLMWrapper(
            ChatGroq(
                model=settings.primary_model,
                groq_api_key=settings.groq_api_key,
                temperature=0,
            )
        )
        _ragas_embeddings = LangchainEmbeddingsWrapper(
            HuggingFaceEmbeddings(model_name=settings.embedding_model)
        )
    return _ragas_llm, _ragas_embeddings


async def run_ragas_eval(
    query: str,
    answer: str,
    contexts: list[str],
    ground_truth: str | None = None,
) -> EvalResult:
    """
    Runs RAGAS evaluation using Groq as the LLM judge
    and sentence-transformers for embeddings (both free).
    """
    from datasets import Dataset
    from ragas import evaluate
    from ragas.metrics.collections import faithfulness, answer_relevancy, context_precision

    ragas_llm, ragas_embeddings = _get_ragas_components()

    data = {
        "question": [query],
        "answer": [answer],
        "contexts": [contexts],
    }
    metrics = [faithfulness, answer_relevancy]
    if ground_truth:
        data["ground_truth"] = [ground_truth]
        metrics.append(context_precision)

    for metric in metrics:
        metric.llm = ragas_llm
        metric.embeddings = ragas_embeddings

    dataset = Dataset.from_dict(data)
    result = evaluate(dataset, metrics=metrics)
    scores = result.to_pandas().iloc[0]

    return EvalResult(
        faithfulness=round(float(scores.get("faithfulness", 0)), 4),
        answer_relevancy=round(float(scores.get("answer_relevancy", 0)), 4),
        context_precision=round(float(scores.get("context_precision", 0)), 4) if ground_truth else None,
    )
