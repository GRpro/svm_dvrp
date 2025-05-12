# import socket
#
# def recv_until_newline(sock) -> str:
#     """Reads from the socket until a newline is encountered."""
#     data = b""
#     while True:
#         chunk = sock.recv(1)  # Read one byte at a time
#         if not chunk:
#             break  # connection closed
#         data += chunk
#         if chunk == b"\n":
#             break
#     return data.decode().strip()  # remove trailing newline
#
# def main():
#     host = 'localhost'
#     port = 9999
#     message = "dynamic_request;21600;c3\n"
#
#     try:
#         with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
#             print(f"Connecting to {host}:{port}...")
#             sock.connect((host, port))
#
#             print(f"Sending: {message.strip()}")
#             sock.sendall(message.encode())
#
#             # Wait for response ending with newline
#             response = recv_until_newline(sock)
#             print(f"Received: {response}")
#
#     except ConnectionRefusedError:
#         print("Connection refused. Make sure the server is running on port 9999.")
#     except Exception as e:
#         print(f"An error occurred: {e}")
#
# if __name__ == "__main__":
#     main()
