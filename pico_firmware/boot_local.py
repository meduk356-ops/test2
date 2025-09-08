import supervisor
import usb_cdc
import usb_hid

# Increase buffer size for better performance
try:
    supervisor.set_next_serial_buffer_size(1024)
except:
    pass

# Disable terminal escape codes
try:
    supervisor.status_bar.console = False
except:
    pass

# USB Configuration:
# - Single data port (no console) to avoid port confusion
# - HID keyboard and mouse
try:
    usb_cdc.enable(console=False, data=True)  # Data port only
    usb_hid.enable((usb_hid.Device.KEYBOARD, usb_hid.Device.MOUSE))
except:
    pass