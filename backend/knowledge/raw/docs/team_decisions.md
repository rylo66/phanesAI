# Team Decisions (Phanes)

## Architecture Decisions

### Multi-Agent System

We chose a multi-agent architecture instead of a single model to:

- Break down complex tasks
- Assign specialized roles
- Improve modularity

### Memory Separation

We separated memory into:

- Knowledge Memory → external data
- Run Memory → execution history

Reason:

- Cleaner structure
- Better retrieval targeting
- Easier scaling

## Technology Choices

### ChromaDB

Used for vector storage because:

- Simple local setup
- Works well with embeddings
- Good for prototyping

### Ollama

Used for local LLM because:

- Runs offline
- No API cost
- Easy integration

## Embedding Model

Switched from:

- `qwen3-embedding` → too heavy

To:

- `nomic-embed-text` → lightweight and stable

## Development Strategy

- Start with small datasets
- Validate ingestion pipeline first
- Optimize speed later
- Use fast mode for local testing

## Key Tradeoffs

| Decision              | Tradeoff                              |
| --------------------- | ------------------------------------- |
| Local LLM             | slower but free                       |
| Small embedding model | faster but slightly less accurate     |
| Fast mode             | less realistic but better for testing |

## Conclusion

The system prioritizes modularity, scalability, and learning over raw speed during early development.
