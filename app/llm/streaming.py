# streaming.py
from groq import Groq
import os

client = Groq(
    api_key=os.getenv("GROQ_API_KEY")
)


def stream_answer(prompt: str):

    response = client.chat.completions.create(
        model="openai/gpt-oss-120b",
        temperature=0.1,
        max_tokens=700,
        messages=[
            {
                "role": "user",
                "content": prompt
            }
        ],
        stream=True
    )

    for chunk in response:
        if chunk.choices:
            delta = chunk.choices[0].delta

            if delta and delta.content:
                yield delta.content