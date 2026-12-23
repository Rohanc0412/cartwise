# Cartwise architecture

## Services
| Service | Tech | Port | Owns |
| --- | --- | --- | --- |
| storefront | Next.js, TypeScript | 3100 | pages, UI, event tracking |
| commerce-api | FastAPI | 8101 | catalog, sessions, cart, inventory, holds, orders, checkout, outbox |
| search-api | FastAPI | 8102 | keyword + semantic search, reranker, recommendations, review Q&A |
| postgres + pgvector | Postgres 16 | 5442 | source of truth, full-text index, embeddings |
| redis | Redis 7 | 6389 | carts, sessions, waiting room, caches, recent views |
| redpanda | Kafka API | 19192 | topics: orders, shopper-events |
| redpanda-console | | 8180 | debugging topics |
| prometheus / grafana | | 9190 / 3101 | metrics and dashboard |

## Data flow
- The storefront calls commerce-api (selling) and search-api (ranking); both read the same Postgres.
- commerce-api owns the schema and migrations; search-api only reads.
- Orders write an outbox row in the same transaction; a publisher sends it to the orders topic.
- Views and add-to-cart events go to shopper-events; a consumer keeps recent views in Redis.
- Offline pipelines build embeddings and train LightGBM rankers from Postgres data and save models
  to models/ (S3 in production); search-api loads them at startup.
