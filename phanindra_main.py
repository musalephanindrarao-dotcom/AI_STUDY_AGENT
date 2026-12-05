import requests

print("AI STUDY AGENT")
print("Type 'exit' to stop")

messages = []

while True:
    question = input("\nYou: ")

    if question.lower() == "exit":
        print("Goodbye!")
        break

    messages.append({
        "role": "user",
        "content": question
    })

    try:
        response = requests.post(
            "http://localhost:11434/api/chat",
            json={
                "model": "llama3.2",
                "messages": messages,
                "stream": False
            },
            timeout=120
        )

        response.raise_for_status()

        answer = response.json()["message"]["content"]

        print("\nAI:", answer)

        messages.append({
            "role": "assistant",
            "content": answer
        })

    except Exception as e:
        print("Error:", e)