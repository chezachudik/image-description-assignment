"""
Usage:
    python ImageDescriptionClient.py [server_ip] [port]
The client supports six commands: UPLOAD, LIST, DESCRIBE, DOWNLOAD, REMOVE and QUIT.
Each command and each of its values is entered on a separate line.
Only the Python standard library is used.
"""
import os
import socket
import sys

DEFAULT_HOST="127.0.0.1"
DEFAULT_PORT=18333
HEADER_SIZE=10
MAX_MESSAGE_BYTES=5*1024*1024
MAX_COMMAND_BYTES=1024
MAX_FILENAME_LENGTH=255

CLIENT_PREFIX="client: "
SERVER_PREFIX="server: "


class ServerClosedError(Exception):
    """Raised when the server closes the connection unexpectedly."""

def recv_exact(sock, count):
    data=bytearray()
    while len(data)<count:
        chunk=sock.recv(min(count-len(data), 65536))
        if not chunk:
            return None
        data.extend(chunk)
    return bytes(data)


def send_message(sock, payload):
    if isinstance(payload, str):
        payload=payload.encode("utf-8")
    length=len(payload)
    if not 1<=length<=MAX_MESSAGE_BYTES:
        raise ValueError("Invalid message length")
    header=f"{length:0{HEADER_SIZE}d}".encode("ascii")
    sock.sendall(header + payload)


def receive_message(sock):
    header=recv_exact(sock, HEADER_SIZE)
    if header is None:
        raise ServerClosedError("Connection closed by server")
    if not header.isdigit():
        raise ServerClosedError("Invalid length header from server")
    length=int(header.decode("ascii"))
    if not 1<=length<=MAX_MESSAGE_BYTES:
        raise ServerClosedError("Invalid message length from server")
    data=recv_exact(sock, length)
    if data is None:
        raise ServerClosedError("Connection closed during a message")
    return data


def receive_text(sock):
    return receive_message(sock).decode("utf-8", errors="replace")


def client_print(text):
    print(CLIENT_PREFIX + text, flush=True)


def server_print(reply):
    for line in reply.split("\n"):
        print(SERVER_PREFIX + line, flush=True)


def read_line():
    return input(CLIENT_PREFIX).strip()


def clean_path(text):
    text=text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text=text[1:-1]
    return os.path.expanduser(text)


def command_fits(text):
    if len(text.encode("utf-8")) > MAX_COMMAND_BYTES:
        client_print("ERROR - Command is too long")
        return False
    return True


def do_upload(sock, argument):
    path=clean_path(argument if argument else read_line())
    if not path:
        client_print("ERROR - File not found")
        return
    if not os.path.exists(path):
        client_print("ERROR - File not found")
        return
    if not os.path.isfile(path):
        client_print("ERROR - Not a regular file")
        return
    size=os.path.getsize(path)
    if size == 0:
        client_print("ERROR - File is empty")
        return
    if size > MAX_MESSAGE_BYTES:
        client_print("ERROR - File is larger than 5 MiB")
        return
    filename=os.path.basename(path)
    if len(filename) > MAX_FILENAME_LENGTH:
        client_print("ERROR - Filename is longer than 255 characters")
        return
    try:
        with open(path, "rb") as file:
            data=file.read()
    except OSError:
        client_print("ERROR - File cannot be read")
        return
    if not 1<=len(data)<=MAX_MESSAGE_BYTES:
        client_print("ERROR - File is larger than 5 MiB")
        return
    command="UPLOAD " + filename
    if not command_fits(command):
        return
    send_message(sock, command)
    send_message(sock, data)
    server_print(receive_text(sock))


def do_list(sock):
    send_message(sock, "LIST")
    server_print(receive_text(sock))


def do_describe(sock, argument):
    image_id=argument if argument else read_line()
    command="DESCRIBE " + image_id
    if not command_fits(command):
        return
    send_message(sock, command)
    server_print(receive_text(sock))


def do_download(sock, argument):
    image_id=argument if argument else read_line()
    output_path=clean_path(read_line())
    command="DOWNLOAD " + image_id
    if not command_fits(command):
        return
    if not output_path:
        client_print("ERROR - Invalid output path")
        return
    if os.path.exists(output_path):
        client_print("ERROR - File already exists")
        return
    folder=os.path.dirname(os.path.abspath(output_path))
    if not os.path.isdir(folder):
        client_print("ERROR - Output folder does not exist")
        return

    send_message(sock, command)
    reply=receive_text(sock)
    server_print(reply)
    if reply != "OK" and not reply.startswith("OK "):
        return

    data=receive_message(sock)
    try:
        with open(output_path, "xb") as file:
            file.write(data)
    except FileExistsError:
        client_print("ERROR - File already exists")
        return
    except OSError:
        client_print("ERROR - Cannot save file")
        return
    client_print("Saved to " + output_path)


def do_remove(sock, argument):
    image_id=argument if argument else read_line()
    command="REMOVE " + image_id
    if not command_fits(command):
        return
    send_message(sock, command)
    server_print(receive_text(sock))


def do_quit(sock):
    send_message(sock, "QUIT")
    reply=receive_text(sock)
    server_print(reply)
    return reply == "OK"


def do_other(sock, line):
    if not command_fits(line):
        return
    send_message(sock, line)
    server_print(receive_text(sock))

def parse_arguments(argv):
    host=argv[1] if len(argv) > 1 else DEFAULT_HOST
    port_text=argv[2] if len(argv) > 2 else str(DEFAULT_PORT)
    if len(argv) > 3:
        sys.exit("Usage: python ImageDescriptionClient.py [server_ip] [port]")
    try:
        port=int(port_text)
    except ValueError:
        port=-1
    if not 0<port<=65535:
        sys.exit("ERROR - Invalid port number: " + port_text)
    return host, port


def connect(host, port):
    """Open an IPv4 TCP connection to the server."""
    sock=socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.connect((host, port))
    except OSError:
        sock.close()
        sys.exit(f"ERROR - Cannot connect to {host}:{port}")
    return sock


def run(sock):
    """Read commands from the terminal until QUIT or the connection ends."""
    while True:
        try:
            line=read_line()
        except (EOFError, KeyboardInterrupt):
            print(flush=True)
            try:
                do_quit(sock)
            except (OSError, ServerClosedError, ValueError):
                pass
            return
        if not line:
            continue

        parts=line.split(maxsplit=1)
        command=parts[0].upper()
        argument=parts[1].strip() if len(parts) > 1 else ""
        try:
            if command == "UPLOAD":
                do_upload(sock, argument)
            elif command == "LIST" and not argument:
                do_list(sock)
            elif command == "DESCRIBE":
                do_describe(sock, argument)
            elif command == "DOWNLOAD":
                do_download(sock, argument)
            elif command == "REMOVE":
                do_remove(sock, argument)
            elif command == "QUIT" and not argument:
                if do_quit(sock):
                    return
            else:
                do_other(sock, line)
        except (EOFError, KeyboardInterrupt):
            print(flush=True)
            client_print("ERROR - Input ended")
            try:
                do_quit(sock)
            except (OSError, ServerClosedError, ValueError):
                pass
            return
        except ServerClosedError as error:
            client_print("ERROR - " + str(error))
            return
        except OSError:
            client_print("ERROR - Connection to the server was lost")
            return


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    host, port=parse_arguments(sys.argv)
    sock=connect(host, port)
    try:
        run(sock)
    finally:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        sock.close()


if __name__ == "__main__":
    main()
