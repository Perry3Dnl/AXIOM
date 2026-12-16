"""The AXIOM device interface: what an AXIOM program may ask of the device it runs on.

AXIOM programs talk only to this interface. Each platform has a backend that implements it
(Android: core/native/android/device.py). A program written against it runs unchanged on every
platform that has a backend; a backend that cannot offer something says so through the call's
answer (for example device_sensor_on returns 0), never by changing the meaning of a call.

Every call has an explicit effect in the registry. Private callers infer transitive effects;
exports and explicit declarations must include them (docs/FUNCTION_CONTRACTS.md).
The full device description is INTERFACE.md.
"""
# Capability identities, arities and effects have one source: the registry.
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'compiler'))
from axc_registry import APP_CALLS
CALLS = {name: (arity, effects[0])
         for name, (_, arity, effects, _) in APP_CALLS.items()
         if name.startswith('device_')}
# *_state(..., field): field 0 support, 1 availability, 2 permission. Codes per field; 0 is always
# "unknown". A state call never prompts and never starts anything.
STATE={0:{0:"unknown",1:"supported",2:"unsupported"},
       1:{0:"unknown",1:"ready",2:"temporarily unavailable"},
       2:{0:"unknown",1:"not required",2:"granted",3:"promptable",4:"denied",5:"restricted"}}
EFFECTS={effect for _, effect in CALLS.values()}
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

# Shared optional UI callback arities; platform adapters supply these arguments.
UI_OPTIONAL_ARITY={"ui_move":3,"ui_cancel":0,"ui_lost":0,"ui_lifecycle":1,"ui_key":4}
