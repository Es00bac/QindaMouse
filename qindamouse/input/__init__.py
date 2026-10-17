"""Linux input for the QindaMouse input service, standard library only.

``codes``   event codes from the kernel uapi headers; HID usage and text tables
``evdev``   a mouse's /dev/input/event* nodes: discovery, capabilities, grab, events
``uinput``  virtual input devices: the clones of grabbed nodes and the actions device
``engine``  what a software-bound button does: actions, host macros, timing
``x11``     a minimal X11 protocol client (the focused window's WM_CLASS)
``focus``   which application is focused: X11, the QindaQt desktop, or unavailable
``status``  the service's status file and the permission checks the UI shows

Nothing here imports Qt or any binding library; ``qindamouse.service`` puts it
together.
"""
