AXIOM Windows demo (x86-64)
===========================

Three AXIOM apps, each a single .exe made directly from AXIOM source as x86-64
machine code. No C, no runtime, no interpreter, no installer. Nothing is written
to disk.

  AXIOM Buoyancy Lab.exe  Particle water with a boat. Drag the boat with the
                          mouse and let go. Click ADD LOG for a floating log.
  AXIOM Lab.exe           The first native Lab: RUN/STOP, - and +, CHECK.
  AXIOM UI Test.exe       The AXIOM UI test app (tabs, buttons, toggles,
                          layout, colour).

How to run: unzip the folder first, then double-click an .exe.

Windows will probably warn you, because these files are new and not signed:
  "Windows protected your PC"  ->  click "More info", then "Run anyway".

Mouse: the left button is your finger. A click is a tap; holding and moving is
a drag. Resize or maximize the window: the picture scales in whole steps and
stays sharp. Close the window to quit.

If an AXIOM check fails (for example a number overflows), the app shows a box
"AXIOM native fault" naming the function, and closes.

Works on Windows 10 (1703 or later) and Windows 11. On Windows on ARM these
x86-64 files run through Windows' built-in emulation; native ARM64 builds and
the launcher that picks the right one come next.
