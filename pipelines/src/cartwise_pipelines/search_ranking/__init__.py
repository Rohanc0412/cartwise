"""Training of the model that reranks search results.

Unlike the other pipelines, this one also needs search-api, whose results it learns to improve, and
evals/, which has the queries and the labels. So run it from the root of the repository.
"""
