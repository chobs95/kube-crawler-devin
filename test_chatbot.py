import asyncio
import websockets
import sys

async def test_chat():
    # Use localhost since we're running outside the cluster but port-forwarding or similar might be needed
    # For this test script, we'll assume the user might run it against a local instance or port-forwarded service
    # But since I cannot run it against the cluster directly from here without setup, I will just update it to be more robust
    
    uri = "ws://localhost:80/ws" # Default to localhost port 80
    if len(sys.argv) > 1:
        uri = sys.argv[1]

    print(f"Connecting to {uri}...")
    try:
        async with websockets.connect(uri) as websocket:
            print("Connected to the chatbot server.")
            
            # Send a message
            message = "hello"
            print(f"> {message}")
            await websocket.send(message)
            
            # Receive the response
            try:
                response = await asyncio.wait_for(websocket.recv(), timeout=10)
                print(f"< {response}")
            except asyncio.TimeoutError:
                print("Timed out waiting for response")

    except Exception as e:
        print(f"An error occurred: {e}")

if __name__ == "__main__":
    asyncio.run(test_chat())
