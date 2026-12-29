from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:31415/v1",
    api_key="freellmapi-6b283a435e8e53e8bf23858be6b9e772e378ed881174bc87"
)

try:
    response = client.chat.completions.create(
        model="auto",
        messages=[
            {
                "role": "user",
                "content": "Halo Lumi, perkenalkan dirimu."
            }
        ]
    )

    print("\n===cd E:\Lumi
pip install fastapi uvicorn python-dotenv openai LUMI ===")
    print(response.choices[0].message.content)

except Exception as e:
    print("Terjadi kesalahan:", e)