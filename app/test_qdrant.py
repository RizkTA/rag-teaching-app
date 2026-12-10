
from dotenv import load_dotenv
from qdrant_client import QdrantClient
import os

load_dotenv()

url = os.getenv("QDRANT_URL")
api_key = os.getenv("QDRANT_API_KEY")

print("Testing Qdrant...")
print("URL:", url)

try:
    client = QdrantClient(
        url=url,
        api_key=api_key,
        timeout=30,
        check_compatibility=False,
    )

    result = client.get_collections()

    print("SUCCESS: Connected to Qdrant!")

    for collection in result.collections:
        print("Collection:", collection.name)

    client.close()

except Exception as e:
    print("CONNECTION FAILED")
    print(type(e).__name__)
    print(str(e))
