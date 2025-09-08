import time
import board
import digitalio
import usb_hid
import usb_cdc
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keycode import Keycode
from adafruit_hid.mouse import Mouse

# --- Configuration ---
DEBUG_MODE = True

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
    except:
        pass

def blink_led(duration=0.1, count=1):
    if LED_AVAILABLE:
        for _ in range(count):
            led.value = True
            time.sleep(duration)
            led.value = False
            time.sleep(duration)

# --- Console Print ---
def console_debug_print(s):
    if DEBUG_MODE and hasattr(usb_cdc, 'console') and usb_cdc.console:
        try:
            usb_cdc.console.write((str(s) + "\r\n").encode('utf-8'))
        except:
            pass

console_debug_print("DEVICE_INFO: Pi Pico LOCAL firmware starting")

# --- Setup Keyboard & Mouse ---
kbd = None
mouse = None

# --- Keyboard State Tracking ---
active_keys = set()
last_sent_keys = set()

try:
    kbd = Keyboard(usb_hid.devices)
    console_debug_print("DEVICE_DEBUG: Keyboard initialized")
except Exception as e:
    console_debug_print(f"DEVICE_ERROR: Keyboard init failed: {e}")

try:
    mouse = Mouse(usb_hid.devices)
    console_debug_print("DEVICE_DEBUG: Mouse initialized")
except Exception as e:
    console_debug_print(f"DEVICE_ERROR: Mouse init failed: {e}")

def _send_current_hid_report():
    """Send only HID state changes."""
    global last_sent_keys
    
    if not kbd:
        return

    try:
        # Calculate changes
        keys_to_release = last_sent_keys - active_keys
        keys_to_press = active_keys - last_sent_keys
        
        # Send only changes
        for key in keys_to_release:
            kbd.release(key)
        for key in keys_to_press:
            kbd.press(key)
        
        last_sent_keys = active_keys.copy()
        
        if keys_to_release or keys_to_press:
            console_debug_print(f"DEVICE_DEBUG: HID Changes: +{len(keys_to_press)} -{len(keys_to_release)}")
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Failed to send HID: {e}")

# Modifier prevention configuration
MODIFIER_PREVENTION = {
    Keycode.ESCAPE: [Keycode.ALT, Keycode.CONTROL],           # Alt+Esc, Ctrl+Esc
    Keycode.ENTER: [Keycode.ALT, Keycode.RIGHT_ALT]          # Alt+Enter
}

def update_keyboard(keycode=None, action=None):
    """Update keyboard state and send HID report."""
    if not kbd:
        return False
    
    state_changed = False
    
    try:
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
        elif action == 'release' and keycode:
            if keycode in active_keys:
                active_keys.discard(keycode)
                state_changed = True
        elif action == 'clear':
            if active_keys:
                active_keys.clear()
                state_changed = True
        
        if state_changed:
            _send_current_hid_report()
        
        return True
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Keyboard update failed: {e}")
        return False

# --- BezMouse Implementation ---
def smooth_mouse_move(dx, dy):
    """Smooth mouse movement with Bezier curves."""
    if not mouse:
        return
        
    # Quick path for small movements
    if abs(dx) <= 3 and abs(dy) <= 3:
        mouse.move(x=dx, y=dy)
        return
    
    # Calculate distance
    dist_sq = dx * dx + dy * dy
    distance = int((dist_sq ** 0.5) + 0.5)
    
    # Generate points with ~30px spacing
    num_points = max(2, distance // 30)
    
    # Control point with variation
    cp_x = dx // 2
    cp_y = dy // 2
    time_var = int(time.monotonic() * 1000) % 20 - 10
    cp_x += time_var
    cp_y += time_var
    
    # Generate path
    curr_x = curr_y = 0
    
    for i in range(num_points + 1):
        t = i / num_points
        # Ease-in-out
        t = t * t * (3 - 2 * t)
        
        # Quadratic Bezier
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

# Key Name to Keycode Mapping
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

# --- Device Communication ---
DEVICE_SYNC_COUNTER = 0

def send_response(success):
    """Send command response via USB"""
    global DEVICE_SYNC_COUNTER
    DEVICE_SYNC_COUNTER = (DEVICE_SYNC_COUNTER + 1) % 100
    
    response = b"1\n" if success else b"0\n"
    try:
        if hasattr(usb_cdc, 'data') and usb_cdc.data:
            usb_cdc.data.write(response)
    except Exception as e:
        console_debug_print(f"DEVICE_ERROR: Response send failed: {e}")

def process_command(cmd, args):
    """Process USB commands"""
    cmd = cmd.upper()
    # Only lowercase args for commands that need it (not for numeric args)
    if cmd in ["MOUSE_MOVE_REL"]:
        args = args if args else ""
    else:
        args = args.lower() if args else ""
    
    if cmd == "PING":
        send_response(True)
    elif cmd == "HID_PRESS":
        if kbd and args in KEY_NAME_TO_KEYCODE:
            update_keyboard(KEY_NAME_TO_KEYCODE[args], 'press')
            send_response(True)
        else:
            send_response(False)
    elif cmd == "HID_RELEASE":
        if kbd and args in KEY_NAME_TO_KEYCODE:
            update_keyboard(KEY_NAME_TO_KEYCODE[args], 'release')
            send_response(True)
        else:
            send_response(False)
    elif cmd == "HID_CLEAR":
        if kbd:
            update_keyboard(None, 'clear')
            send_response(True)
        else:
            send_response(False)
    elif cmd == "MOUSE_MOVE_REL":
        if mouse:
            try:
                parts = args.split(" ")
                if len(parts) != 2:
                    send_response(False)
                else:
                    dx = parse_int(parts[0])
                    dy = parse_int(parts[1])
                    smooth_mouse_move(dx, dy)
                    send_response(True)
            except:
                send_response(False)
        else:
            send_response(False)
    elif cmd == "MOUSE_CLICK":
        if mouse:
            btn = args.upper()
            if btn == "LEFT":
                mouse.click(Mouse.LEFT_BUTTON)
                send_response(True)
            elif btn == "RIGHT":
                mouse.click(Mouse.RIGHT_BUTTON)
                send_response(True)
            elif btn == "MIDDLE":
                mouse.click(Mouse.MIDDLE_BUTTON)
                send_response(True)
            else:
                send_response(False)
        else:
            send_response(False)
    else:
        send_response(False)

# --- Main Loop ---
console_debug_print("DEVICE_INFO: Entering main loop...")
while True:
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
                        
                        if cmd_upper:
                            process_command(cmd_upper, args_str)
                except:
                    send_response(False)
        except Exception as e:
            console_debug_print(f"DEVICE_ERROR: USB processing: {e}")
    
    time.sleep(0.0001)