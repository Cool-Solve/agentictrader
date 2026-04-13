from .base import FundamentalsView, SentimentView, TechnicalView, View


def fetch_fundamentals(*args, **kwargs):
    from .fundamentals import fetch

    return fetch(*args, **kwargs)


def score_sentiment(*args, **kwargs):
    from .sentiment import score

    return score(*args, **kwargs)


def score_technical(*args, **kwargs):
    from .technical import score

    return score(*args, **kwargs)

__all__ = [
    "FundamentalsView",
    "SentimentView",
    "TechnicalView",
    "View",
    "fetch_fundamentals",
    "score_sentiment",
    "score_technical",
]
