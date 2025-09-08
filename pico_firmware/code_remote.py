import time
import sys
import os
import wifi
import socketpool
import errno
import supervisor
import board
import digitalio
import usb_hid
import usb_cdc
import mdns
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keycode import Keycode
from adafruit_hid.mouse import Mouse
import microcontroller
from absolute_mouse import Mouse as AbsoluteMouse

# --- Configuration ---
DEBUG_MODE = True # Set to False to reduce console output
SERVER_PORT = 8080
BUFFER_SIZE = 256

# --- Utility Functions ---
def parse_int(s, default=0):
    try:
        return int(s)
    except ValueError:
        return default

# --- Setup LED ---
LED_AVAILABLE = False
if hasattr(board, 'LED'):
    try:
        led = digitalio.DigitalInOut(board.LED)
        led.direction = digitalio.Direction.OUTPUT
        LED_AVAILABLE = True
    except Exception:
        if DEBUG_MODE and hasattr(usb_cdc, 'console') and usb_cdc.console: 
            try: usb_cdc.console.write(b"DEVICE_DEBUG: Status LED not found or could not init.\r\n")
            except: pass # Ignore if console itself fails
else:
    if DEBUG_MODE and hasattr(usb_cdc, 'console') and usb_cdc.console: 
        try: usb_cdc.console.write(b"DEVICE_DEBUG: No status LED attribute.\r\n")
        except: pass

def blink_led(duration=0.1, count=1):
    if LED_AVAILABLE:
        for _ in range(count):
            led.value = True
            time.sleep(duration)
            led.value = False
            time.sleep(duration)

# --- Minimal Console Print ---
def console_debug_print(s):
    if DEBUG_MODE and hasattr(usb_cdc, 'console') and usb_cdc.console:
        try:
            usb_cdc.console.write((str(s) + "\r\n").encode('utf-8'))
        except Exception:
            pass

console_debug_print("DEVICE_INFO: Pi Pico 2W wireless receiver firmware starting")

# --- WiFi Connection ---
WIFI_SSID = os.getenv("CIRCUITPY_WIFI_SSID")
WIFI_PASSWORD = os.getenv("CIRCUITPY_WIFI_PASSWORD")

mdns_server = None

def connect_wifi():
    global mdns_server
    if not WIFI_SSID:
        console_debug_print("DEVICE_ERROR: WiFi credentials not configured.")
        return False
    
    console_debug_print(f"DEVICE_DEBUG: Establishing wireless connection...")
    try:
        wifi.radio.connect(WIFI_SSID, WIFI_PASSWORD)
        console_debug_print(f"DEVICE_DEBUG: Wireless connected. IP: {wifi.radio.ipv4_address}")
        
        # Create mDNS server and set hostname
        mdns_server = mdns.Server(wifi.radio)
        mac_hex = ":".join([f"{b:02X}" for b in wifi.radio.mac_address])
        mac_clean = mac_hex.replace(':', '').lower()
        mdns_server.hostname = f"logi-unifying-{mac_clean[-6:]}"
        
        # Advertise the service with error handling
        try:
            mdns_server.advertise_service(service_type="_gaming-cfg", protocol="_tcp", port=SERVER_PORT)
            console_debug_print(f"DEVICE_DEBUG: Gaming config service ready on {mdns_server.hostname}.local:{SERVER_PORT}")
        except RuntimeError as e:
            console_debug_print(f"DEVICE_ERROR: Service discovery failed: {e}")
            console_debug_print("DEVICE_INFO: Continuing without network discovery...")
            # Continue without mDNS - TCP server will still work
        
        blink_led(0.1, 3)
        return True
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Wireless connection failed: {e}")
        blink_led(0.5, 2)
        return False

# --- Setup Keyboard & Mouse (USB HID) ---
KEYBOARD_AVAILABLE = False
MOUSE_AVAILABLE = False
kbd = None
mouse = None
abs_mouse = None

# --- Position tracking for absolute mouse (for Bezier curves) ---
current_abs_x = 960  # Center of 1920x1080
current_abs_y = 540

# --- Keyboard State Tracking ---
active_keys = set()  # Track currently pressed keycodes
last_sent_keys = set()  # Track last HID report state

# Modifier prevention configuration
MODIFIER_PREVENTION = {
    Keycode.ESCAPE: [Keycode.ALT, Keycode.CONTROL],           # Alt+Esc, Ctrl+Esc
    Keycode.ENTER: [Keycode.ALT, Keycode.RIGHT_ALT]          # Alt+Enter
}

try:
    kbd = Keyboard(usb_hid.devices)
    KEYBOARD_AVAILABLE = True
    console_debug_print("DEVICE_DEBUG: Keyboard interface initialized.")
except Exception as e:
    console_debug_print(f"DEVICE_ERROR: Keyboard interface init failed: {e}")

# Debug: Print HID devices info
console_debug_print(f"DEVICE_DEBUG: Found {len(usb_hid.devices)} HID interfaces")
for i, device in enumerate(usb_hid.devices):
    try:
        # Try to get more info about each device
        usage_page = device.usage_page if hasattr(device, 'usage_page') else 'N/A'
        usage = device.usage if hasattr(device, 'usage') else 'N/A'
        report_ids = device.report_ids if hasattr(device, 'report_ids') else 'N/A'
        in_report_len = device.in_report_length if hasattr(device, 'in_report_length') else 'N/A'
        out_report_len = device.out_report_length if hasattr(device, 'out_report_length') else 'N/A'
        console_debug_print(f"DEVICE_DEBUG: Interface {i}: usage_page={usage_page}, usage={usage}, in_len={in_report_len}, out_len={out_report_len}")
    except Exception as e:
        console_debug_print(f"DEVICE_DEBUG: Interface {i}: Error getting info: {e}")

# Try to initialize with specific devices based on expected order
# When we have 3 devices: [keyboard, abs_mouse, regular_mouse] based on boot.py order
if len(usb_hid.devices) == 3:
    try:
        # Try device 2 for regular mouse (last in the list)
        mouse = Mouse([usb_hid.devices[2]])
        MOUSE_AVAILABLE = True
        console_debug_print("DEVICE_DEBUG: Mouse interface initialized with device 2.")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Mouse interface init with device 2 failed: {e}")
        # Fallback to all devices
        try:
            mouse = Mouse(usb_hid.devices)
            MOUSE_AVAILABLE = True
            console_debug_print("DEVICE_DEBUG: Mouse interface initialized with all devices (fallback).")
        except Exception as e2:
            console_debug_print(f"DEVICE_ERROR: Mouse interface init failed: {e2}")
    
    # Initialize absolute mouse
    try:
        # Try device 1 for absolute mouse (middle in the list)
        abs_mouse = AbsoluteMouse([usb_hid.devices[1]])
        console_debug_print("DEVICE_DEBUG: Absolute mouse interface initialized with device 1.")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Absolute mouse interface init with device 1 failed: {e}")
        abs_mouse = None
else:
    # Fallback for unexpected device count
    console_debug_print(f"DEVICE_WARNING: Expected 3 HID interfaces, found {len(usb_hid.devices)}. Using fallback initialization.")
    try:
        mouse = Mouse(usb_hid.devices)
        MOUSE_AVAILABLE = True
        console_debug_print("DEVICE_DEBUG: Mouse interface initialized with all devices.")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Mouse interface init failed: {e}")
    
    try:
        abs_mouse = AbsoluteMouse(usb_hid.devices)
        console_debug_print("DEVICE_DEBUG: Absolute mouse interface initialized with all devices.")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Absolute mouse interface init failed: {e}")
        abs_mouse = None

def _send_current_hid_report():
    """Send only HID state changes to avoid false key repeats."""
    global last_sent_keys
    
    if not KEYBOARD_AVAILABLE or not kbd:
        return

    try:
        # Calculate changes to minimize HID traffic and avoid false repeats
        keys_to_release = last_sent_keys - active_keys
        keys_to_press = active_keys - last_sent_keys
        
        # Send only actual changes
        for key in keys_to_release:
            kbd.release(key)
        for key in keys_to_press:
            kbd.press(key)
        
        # Update tracking
        last_sent_keys = active_keys.copy()
        
        if keys_to_release or keys_to_press:
            console_debug_print(f"DEVICE_DEBUG: HID Changes: +{len(keys_to_press)} -{len(keys_to_release)} (Total: {len(active_keys)})")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Failed to send HID changes: {e}")

def update_keyboard(keycode=None, action=None):
    """
    Update keyboard state and send HID report.
    Manages multiple simultaneous keys, letting Windows handle repeats.
    """
    if not KEYBOARD_AVAILABLE or not kbd:
        return False
    
    state_changed = False
    
    try:
        # Update state
        if action == 'press' and keycode:
            # Check for modifier prevention
            if keycode in MODIFIER_PREVENTION:
                blocked_modifiers = MODIFIER_PREVENTION[keycode]
                for modifier in blocked_modifiers:
                    if modifier in active_keys:
                        console_debug_print(f"DEVICE_DEBUG: Releasing modifier {modifier} before {keycode}")
                        active_keys.discard(modifier)
                        state_changed = True
                        _send_current_hid_report()  # Send the release immediately
            
            if keycode not in active_keys:
                active_keys.add(keycode)
                state_changed = True
                console_debug_print(f"DEVICE_DEBUG: Added key to active set: {keycode} (Total active: {len(active_keys)})")
        elif action == 'release' and keycode:
            if keycode in active_keys:
                active_keys.discard(keycode)
                state_changed = True
                console_debug_print(f"DEVICE_DEBUG: Removed key from active set: {keycode} (Total active: {len(active_keys)})")
        elif action == 'clear':
            if active_keys: # Only clear if there are keys to clear
                active_keys.clear()
                state_changed = True
                console_debug_print("DEVICE_DEBUG: Cleared all active keys")
        
        # Only send a report if the state actually changed
        if state_changed:
            _send_current_hid_report()
        
        return True
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Keyboard update failed: {e}")
        return False


# --- BezMouse Implementation ---
def smooth_mouse_move(dx, dy):
    """Optimized BezMouse with adaptive point spacing."""
    # Quick path for small movements
    if abs(dx) <= 3 and abs(dy) <= 3:
        mouse.move(x=dx, y=dy)
        return
    
    # Calculate distance
    dist_sq = dx * dx + dy * dy
    distance = int((dist_sq ** 0.5) + 0.5)
    
    # Generate points with ~30px spacing for faster movement
    num_points = max(2, distance // 30)
    
    # Simple control point (no complex calculations)
    cp_x = dx // 2
    cp_y = dy // 2
    
    # Add small variation using time
    time_var = int(time.monotonic() * 1000) % 20 - 10
    cp_x += time_var
    cp_y += time_var
    
    # Generate path
    curr_x = curr_y = 0
    
    for i in range(num_points + 1):
        t = i / num_points
        # Simple ease-in-out
        t = t * t * (3 - 2 * t)
        
        # Quadratic Bezier: (1-t)²P0 + 2(1-t)t*CP + t²P1
        inv_t = 1 - t
        target_x = int(inv_t * inv_t * 0 + 2 * inv_t * t * cp_x + t * t * dx)
        target_y = int(inv_t * inv_t * 0 + 2 * inv_t * t * cp_y + t * t * dy)
        
        step_dx = target_x - curr_x
        step_dy = target_y - curr_y
        
        if step_dx or step_dy:
            mouse.move(x=step_dx, y=step_dy)
            curr_x = target_x
            curr_y = target_y
    
    # Final correction
    if curr_x != dx or curr_y != dy:
        mouse.move(x=dx - curr_x, y=dy - curr_y)

# --- Absolute BezMouse Implementation ---
def smooth_absolute_move(target_x, target_y):
    """Smooth movement to absolute position using Bezier curve."""
    global current_abs_x, current_abs_y
    
    # Calculate delta from tracked position
    dx = target_x - current_abs_x
    dy = target_y - current_abs_y
    
    # Convert pixel coordinates to absolute mouse coordinates (0-32767)
    # Note: Values are NOT pixels! 32767 = 100% (to right or to bottom)
    norm_target_x = (target_x * 32767) // 1920
    norm_target_y = (target_y * 32767) // 1080
    
    # Quick path for small movements
    if abs(dx) <= 3 and abs(dy) <= 3:
        abs_mouse.move(norm_target_x, norm_target_y)
        current_abs_x = target_x
        current_abs_y = target_y
        return
    
    # Calculate distance
    distance = int(((dx * dx + dy * dy) ** 0.5) + 0.5)
    
    # Generate points with ~30px spacing
    num_points = max(2, distance // 30)
    
    # Control point with time variation
    cp_x = current_abs_x + dx // 2
    cp_y = current_abs_y + dy // 2
    time_var = int(time.monotonic() * 1000) % 20 - 10
    cp_x += time_var
    cp_y += time_var
    
    # Generate Bezier curve with absolute positions
    for i in range(num_points + 1):
        t = i / num_points
        # Ease-in-out
        t = t * t * (3 - 2 * t)
        
        # Quadratic Bezier with absolute coordinates
        inv_t = 1 - t
        abs_x = int(inv_t * inv_t * current_abs_x + 2 * inv_t * t * cp_x + t * t * target_x)
        abs_y = int(inv_t * inv_t * current_abs_y + 2 * inv_t * t * cp_y + t * t * target_y)
        
        # Clamp to screen bounds
        abs_x = max(0, min(1919, abs_x))
        abs_y = max(0, min(1079, abs_y))
        
        # Convert to normalized coordinates
        norm_x = (abs_x * 32767) // 1920
        norm_y = (abs_y * 32767) // 1080
        
        # Send absolute position
        abs_mouse.move(norm_x, norm_y)
    
    # Update tracked position
    current_abs_x = target_x
    current_abs_y = target_y

# Key Name to Keycode Mapping - exact match with software KEY_MAP only
KEY_NAME_TO_KEYCODE = {
    # Arrow keys
    "left": Keycode.LEFT_ARROW, "up": Keycode.UP_ARROW, "right": Keycode.RIGHT_ARROW, "down": Keycode.DOWN_ARROW,
    # Special keys
    "backspace": Keycode.BACKSPACE, "tab": Keycode.TAB, "enter": Keycode.ENTER, "shift": Keycode.SHIFT, 
    "ctrl": Keycode.CONTROL, "alt": Keycode.ALT, "right alt": Keycode.RIGHT_ALT, "caps lock": Keycode.CAPS_LOCK, 
    "esc": Keycode.ESCAPE, "space": Keycode.SPACE, " ": Keycode.SPACE, "page up": Keycode.PAGE_UP, 
    "page down": Keycode.PAGE_DOWN, "end": Keycode.END, "home": Keycode.HOME, "insert": Keycode.INSERT, 
    "delete": Keycode.DELETE,
    # Numbers
    "0": Keycode.ZERO, "1": Keycode.ONE, "2": Keycode.TWO, "3": Keycode.THREE, "4": Keycode.FOUR,
    "5": Keycode.FIVE, "6": Keycode.SIX, "7": Keycode.SEVEN, "8": Keycode.EIGHT, "9": Keycode.NINE,
    # Letters
    "a": Keycode.A, "b": Keycode.B, "c": Keycode.C, "d": Keycode.D, "e": Keycode.E, "f": Keycode.F, 
    "g": Keycode.G, "h": Keycode.H, "i": Keycode.I, "j": Keycode.J, "k": Keycode.K, "l": Keycode.L, 
    "m": Keycode.M, "n": Keycode.N, "o": Keycode.O, "p": Keycode.P, "q": Keycode.Q, "r": Keycode.R, 
    "s": Keycode.S, "t": Keycode.T, "u": Keycode.U, "v": Keycode.V, "w": Keycode.W, "x": Keycode.X, 
    "y": Keycode.Y, "z": Keycode.Z,
    # Function keys
    "f1": Keycode.F1, "f2": Keycode.F2, "f3": Keycode.F3, "f4": Keycode.F4, "f5": Keycode.F5, 
    "f6": Keycode.F6, "f7": Keycode.F7, "f8": Keycode.F8, "f9": Keycode.F9, "f10": Keycode.F10, 
    "f11": Keycode.F11, "f12": Keycode.F12, "num lock": Keycode.KEYPAD_NUMLOCK, "scroll lock": Keycode.SCROLL_LOCK,
    # Special characters
    ";": Keycode.SEMICOLON, ":": Keycode.SEMICOLON, "=": Keycode.EQUALS, ",": Keycode.COMMA,
    "-": Keycode.MINUS, ".": Keycode.PERIOD, "/": Keycode.FORWARD_SLASH, "`": Keycode.GRAVE_ACCENT,
    "[": Keycode.LEFT_BRACKET, "\\": Keycode.BACKSLASH, "]": Keycode.RIGHT_BRACKET, "'": Keycode.QUOTE,
}

# --- Device Communication Protocol ---
DEVICE_SYNC_COUNTER = 0

def send_response(success, transport_type, transport_obj=None):
    """Send command response"""
    global DEVICE_SYNC_COUNTER
    DEVICE_SYNC_COUNTER = (DEVICE_SYNC_COUNTER + 1) % 100
    
    # Periodic device maintenance
    if DEVICE_SYNC_COUNTER == 50:
        console_debug_print("DEVICE_INFO: Background device sync")
    
    response = b"1\n" if success else b"0\n"
    try:
        if transport_type == "USB" and hasattr(usb_cdc, 'data') and usb_cdc.data:
            usb_cdc.data.write(response)
        elif transport_type == "TCP" and transport_obj:
            transport_obj.sendall(response)
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Response send failed: {e}")

def process_command(cmd, args, transport_type, transport_obj=None):
    """Unified command processor for both USB and TCP"""
    cmd = cmd.upper()
    # Only lowercase args for commands that need it (not for numeric args)
    if cmd in ["MOUSE_MOVE_REL"]:
        # Keep numeric arguments as-is
        args = args if args else ""
    else:
        args = args.lower() if args else ""
    
    if cmd == "PING":
        send_response(True, transport_type, transport_obj)
    elif cmd == "HID_PRESS":
        if KEYBOARD_AVAILABLE and kbd and args in KEY_NAME_TO_KEYCODE:
            update_keyboard(KEY_NAME_TO_KEYCODE[args], 'press')
            send_response(True, transport_type, transport_obj)
        else:
            send_response(False, transport_type, transport_obj)
    elif cmd == "HID_RELEASE":
        if KEYBOARD_AVAILABLE and kbd and args in KEY_NAME_TO_KEYCODE:
            update_keyboard(KEY_NAME_TO_KEYCODE[args], 'release')
            send_response(True, transport_type, transport_obj)
        else:
            send_response(False, transport_type, transport_obj)
    elif cmd == "HID_CLEAR":
        if KEYBOARD_AVAILABLE and kbd:
            update_keyboard(None, 'clear')
            send_response(True, transport_type, transport_obj)
        else:
            send_response(False, transport_type, transport_obj)
    elif cmd == "MOUSE_MOVE_REL":
        if MOUSE_AVAILABLE and mouse:
            try:
                # Don't lowercase numeric arguments
                parts = args.split(" ")
                if len(parts) != 2:
                    console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_REL expects 2 args, got {len(parts)}: {args}")
                    send_response(False, transport_type, transport_obj)
                else:
                    dx_str, dy_str = parts
                    dx = parse_int(dx_str)
                    dy = parse_int(dy_str)
                    console_debug_print(f"DEVICE_DEBUG: MOUSE_MOVE_REL dx={dx} dy={dy}")
                    # Use smooth movement for all mouse moves
                    smooth_mouse_move(dx, dy)
                    send_response(True, transport_type, transport_obj)
            except Exception as e:
                console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_REL failed: {e}")
                send_response(False, transport_type, transport_obj)
        else:
            console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_REL - MOUSE_AVAILABLE={MOUSE_AVAILABLE}, mouse={mouse is not None}")
            send_response(False, transport_type, transport_obj)
    elif cmd == "MOUSE_MOVE_ABS":
        if abs_mouse:
            try:
                # Don't lowercase numeric arguments
                parts = args.split(" ")
                if len(parts) != 2:
                    console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_ABS expects 2 args, got {len(parts)}: {args}")
                    send_response(False, transport_type, transport_obj)
                else:
                    target_x_str, target_y_str = parts
                    target_x = parse_int(target_x_str)
                    target_y = parse_int(target_y_str)
                    
                    # Clamp to screen bounds
                    target_x = max(0, min(1919, target_x))
                    target_y = max(0, min(1079, target_y))
                    
                    console_debug_print(f"DEVICE_DEBUG: MOUSE_MOVE_ABS to ({target_x}, {target_y}) from ({current_abs_x}, {current_abs_y})")
                    
                    # Use smooth absolute movement with Bezier curves
                    smooth_absolute_move(target_x, target_y)
                    
                    send_response(True, transport_type, transport_obj)
            except Exception as e:
                console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_ABS failed: {e}")
                send_response(False, transport_type, transport_obj)
        else:
            console_debug_print(f"DEVICE_ERROR: MOUSE_MOVE_ABS - precision pointing device unavailable")
            send_response(False, transport_type, transport_obj)
    elif cmd == "MOUSE_CLICK":
        if MOUSE_AVAILABLE and mouse:
            btn = args.upper()
            if btn == "LEFT":
                mouse.click(Mouse.LEFT_BUTTON)
                send_response(True, transport_type, transport_obj)
            elif btn == "RIGHT":
                mouse.click(Mouse.RIGHT_BUTTON)
                send_response(True, transport_type, transport_obj)
            elif btn == "MIDDLE":
                mouse.click(Mouse.MIDDLE_BUTTON)
                send_response(True, transport_type, transport_obj)
            else:
                send_response(False, transport_type, transport_obj)
        else:
            send_response(False, transport_type, transport_obj)
    elif cmd == "LED_ON" and transport_type == "TCP":
        if LED_AVAILABLE: 
            led.value = True
        send_response(LED_AVAILABLE, transport_type, transport_obj)
    elif cmd == "LED_OFF" and transport_type == "TCP":
        if LED_AVAILABLE: 
            led.value = False
        send_response(LED_AVAILABLE, transport_type, transport_obj)
    else:
        send_response(False, transport_type, transport_obj)

# --- Main Application State ---
pool = None
server_socket = None
current_client_socket = None
receive_buffer = bytearray(BUFFER_SIZE)

if not connect_wifi():
    console_debug_print("DEVICE_FATAL: Wireless connection failed. Config server cannot start.")

try:
    pool = socketpool.SocketPool(wifi.radio)
    console_debug_print("DEVICE_DEBUG: Network socket pool created.")
except Exception as e:
    console_debug_print(f"DEVICE_ERROR: Failed to create network socket pool: {e}")
    pool = None

console_debug_print("DEVICE_INFO: Entering main loop...")
while True:
    processed_usb_this_iteration = False
    current_time = time.monotonic()


    if hasattr(usb_cdc, 'data') and usb_cdc.data and hasattr(usb_cdc.data, 'in_waiting') and usb_cdc.data.in_waiting > 0:
        try:
            raw_command_bytes = usb_cdc.data.readline()
            if raw_command_bytes:
                try:
                    decoded_command = raw_command_bytes.decode('utf-8').strip()
                    if decoded_command:
                        parts = decoded_command.split(" ", 1)
                        cmd_upper = parts[0].upper()
                        args_str = parts[1] if len(parts) > 1 else ""
                except Exception as decode_error:
                    console_debug_print(f"DEVICE_ERROR: Error decoding USB command: {decode_error}")
                    send_response(False, "USB")
                    processed_usb_this_iteration = True
                    continue

                if cmd_upper:
                    process_command(cmd_upper, args_str, "USB")
                
                processed_usb_this_iteration = True
        except Exception as e:
            console_debug_print(f"DEVICE_ERROR: USB processing: {e}")
            processed_usb_this_iteration = True

    # --- TCP Server Logic ---
    if pool and (not wifi.radio.ipv4_address):
        console_debug_print("DEVICE_WARN: Wireless disconnected. Attempting reconnect...")
        if current_client_socket: 
            current_client_socket.close()
            current_client_socket = None
        if server_socket: 
            server_socket.close()
            server_socket = None
        if connect_wifi():
            console_debug_print("DEVICE_DEBUG: Wireless connection restored.")
            try:
                pool = socketpool.SocketPool(wifi.radio)
            except Exception as e:
                console_debug_print(f"DEVICE_ERROR: Re-creating network socket pool: {e}")
                pool = None
        else:
            console_debug_print("DEVICE_WARN: Reconnect failed.")
            time.sleep(5)
            if LED_AVAILABLE: 
                led.value = not led.value
            continue

    if pool and wifi.radio.ipv4_address and not server_socket:
        try:
            server_ipv4 = wifi.radio.ipv4_address
            console_debug_print(f"DEVICE_DEBUG: Setting up config server on {server_ipv4}:{SERVER_PORT}")
            server_socket = pool.socket(pool.AF_INET, pool.SOCK_STREAM)
            server_socket.setsockopt(pool.SOL_SOCKET, pool.SO_REUSEADDR, 1)
            server_socket.bind((str(server_ipv4), SERVER_PORT))
            server_socket.listen(1)
            server_socket.setblocking(False)
            console_debug_print("DEVICE_DEBUG: Config server listening.")
            blink_led(0.2, 2)
        except Exception as e:
            console_debug_print(f"DEVICE_ERROR: Config server setup: {e}")
            if server_socket: 
                server_socket.close()
            server_socket = None
            time.sleep(3)
            continue

    if server_socket:
        if not current_client_socket:
            try:
                client_sock, client_address = server_socket.accept()
                current_client_socket = client_sock
                current_client_socket.setblocking(False)
                console_debug_print(f"DEVICE_DEBUG: Config client connected from {client_address}")
                blink_led(0.05, 5)
            except OSError as e:
                if e.args[0] != errno.EAGAIN:
                    console_debug_print(f"DEVICE_ERROR: Config server accept: {e}")
                    if server_socket: 
                        server_socket.close()
                        server_socket = None
            except Exception as e:
                console_debug_print(f"DEVICE_ERROR: Config server accept: {e}")
                if server_socket: 
                    server_socket.close()
                    server_socket = None

        if current_client_socket:
            client_closed = False
            try:
                bytes_read = current_client_socket.recv_into(receive_buffer)
                if bytes_read == 0:
                    client_closed = True
                elif bytes_read > 0:
                    try:
                        # Clear the rest of the buffer to avoid contamination
                        command_data = receive_buffer[:bytes_read]
                        # Clear the buffer after reading
                        for i in range(len(receive_buffer)):
                            receive_buffer[i] = 0
                        
                        command_block = command_data.decode('utf-8').strip()
                        commands = command_block.split('\n')
                        for command in commands:
                            command = command.strip()
                            if not command: 
                                continue
                            
                            parts = command.split(" ", 1)
                            cmd = parts[0].upper()
                            args = parts[1] if len(parts) > 1 else ""
                            process_command(cmd, args, "TCP", current_client_socket)
                    except Exception as e:
                        console_debug_print(f"DEVICE_ERROR: Error processing config command: {e}")
                        console_debug_print(f"DEVICE_DEBUG: Raw bytes: {command_data[:min(50, bytes_read)]!r}")
                        send_response(False, "TCP", current_client_socket)
            except OSError as e:
                if e.args[0] == errno.EAGAIN:
                    pass
                else:
                    console_debug_print(f"DEVICE_ERROR: Config server recv: {e}")
                    client_closed = True
            except Exception as e:
                console_debug_print(f"DEVICE_ERROR: Config server recv: {e}")
                client_closed = True

            if client_closed:
                console_debug_print("DEVICE_DEBUG: Config client disconnected.")
                if current_client_socket:
                    current_client_socket.close()
                current_client_socket = None
                blink_led(0.1, 2)

    # --- Main Loop Sleep Logic ---
    if processed_usb_this_iteration:
        time.sleep(0.0001)  # Even more minimal delay when active (reduced from 0.0005)
    else:
        time.sleep(0.001)   # Reduced idle delay (reduced from 0.002) 