"""The AXIOM device interface: what an AXIOM program may ask of the device it runs on.

AXIOM programs talk only to this interface. Each platform has a backend that implements it
(Android: core/native/android/device.py). A program written against it runs unchanged on every
platform that has a backend; a backend that cannot offer something says so through the call's
answer (for example device_sensor_on returns 0), never by changing the meaning of a call.

Every call is an explicit effect. A function that makes a call must declare its effect, and so
must every function that calls it, up to the UI entries. The full description is INTERFACE.md.
"""
# name: (arity, effect)
CALLS={
 "device_sensor_on":(2,"@Sensor"),   # (kind, hz 0..200) -> 1 the device has it, 0 not
 "device_sensor":(2,"@Sensor"),      # (kind, axis 0..3) -> value in millionths; 4 -> readings so far; 5 -> time of the newest (us)
 "device_sensor_state":(2,"@Sensor"),# (kind, field) -> STATE code
 "device_screen_state":(1,"@Screen"),# (field) -> STATE code
 "device_file_state":(1,"@File"),    # (field) -> STATE code
 "device_place_state":(1,"@Place"),  # (field) -> STATE code
 "device_screen":(1,"@Screen"),      # (what 0..4) -> width px, height px, orientation, dpi, scale
 "device_file_size":(1,"@File"),     # (f) -> words in file f, -1 when missing
 "device_file_read":(2,"@File"),     # (f, i) -> word i (fault when missing)
 "device_file_next":(1,"@File"),     # (f) -> smallest existing file number above f, -1 when none
 "device_file_write":(3,">File"),    # (f, i, value) -> 1 written, 0 refused
 "device_file_delete":(1,">File"),   # (f) -> 1 deleted, 0 was not there
 "device_place_on":(1,"@Place"),     # (on 0/1) -> 1 the device has location; asks permission once
 "device_place":(1,"@Place"),        # (what 0..5) -> latitude, longitude, accuracy, time, fixes, permission
}
# *_state(..., field): field 0 support, 1 availability, 2 permission. Codes per field; 0 is always
# "unknown". A state call never prompts and never starts anything.
STATE={0:{0:"unknown",1:"supported",2:"unsupported"},
       1:{0:"unknown",1:"ready",2:"temporarily unavailable"},
       2:{0:"unknown",1:"not required",2:"granted",3:"promptable",4:"denied",5:"restricted"}}
EFFECTS={"@Sensor","@Screen","@File",">File","@Place"}
# Sensor kinds. Axes follow the screen in its natural orientation: x to the right, y up, z out of
# the screen towards the viewer. Values are in millionths of the unit (9.81 m/s^2 -> 9810000).
SENSORS={
 1:("accelerometer","m/s^2, includes gravity: lying flat face up reads z = +9.81"),
 2:("gyroscope","rad/s, counter-clockwise positive around each axis"),
 3:("magnetometer","microtesla"),
 4:("light","lux, axis 0"),
 5:("pressure","hPa, axis 0"),
 6:("proximity","cm, axis 0"),
 7:("gravity","m/s^2, gravity alone"),
 8:("linear_acceleration","m/s^2, without gravity"),
 9:("rotation","unit quaternion x, y, z, w (axes 0..3) of the device relative to east-north-up"),
 10:("steps","steps since the device started, axis 0"),
 11:("humidity","percent, axis 0"),
 12:("temperature","degrees Celsius of the air, axis 0"),
}
SENSOR_KINDS=max(SENSORS)
FILE_LIMIT=999999999     # file numbers 0..FILE_LIMIT
WORD_LIMIT=1<<20         # word indexes 0..WORD_LIMIT-1 (8 MiB per file)
SCREEN=("width","height","orientation","density","scale")   # orientation: 1 portrait, 2 landscape, 0 unknown
