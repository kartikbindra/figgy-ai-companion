# Figgy Cube: print guide

20 pieces, print one of each. Every piece fits a 180 mm bed. Nothing here has been test printed yet.
**Print the pieces in `../fit-test/` first**, at least `1-screen-holder`. The screen has only about 0.2 mm of room under its two hooks.

**Measure your screen before you print the front.** Cube is made for a screen with an SD card socket on its back:

- About 7 mm from the back of the socket to the front of the glass, with no card in it.
- The glass stands about 2.4 mm above the board. From 2.2 to 2.7 mm is fine.
- Nothing else on the back stands out more than the socket.

If the glass stands nearer 5 mm above the board, the holder has to change first.

**Use the new files.** The front shell (01), plate 1, `1-screen-holder` and fit-test plate 1 changed on 28 December 2026. Older copies hold the screen in the wrong place.

## Which files to use

| Folder | Use it for |
| --- | --- |
| `3mf/` | Your own printer. Six ready-arranged plates, one per material and colour |
| `stl/` | Any printer or slicer. One file per piece, already the right way up |
| `step/` | Print shops that ask for STEP |
| `20-front-plate-1.2mm-smoked-acrylic-x1.dxf` | Having the front plate cut from smoked acrylic |

Sizes are in millimetres. If a slicer asks about units, choose mm and do not scale.

## Settings

0.4 mm nozzle, 0.2 mm layers. Keep each piece the way up it loads. The 3MF plates carry the walls, infill and supports. They do not carry brims, temperatures or your printer's profile, and STL files carry no settings at all.

| Piece | Colour | Weight | Walls / infill | Supports | Notes |
| --- | --- | --- | --- | --- | --- |
| 01 Front shell, PETG | charcoal | 47.7 g | 3 / 15% | no | 66 mm tall |
| 02 Back cover, PETG | charcoal | 11.5 g | 3 / 15% | **yes** | Supports come out through the clip opening |
| 03 Face frame, PETG | charcoal | 2.5 g | 3 / 100% | no | 0.12 mm layers, same spool as 01. In Cura, print it on its own |
| 04 Inner box, PETG | charcoal | 31.8 g | 4 / 40% | no | 55 mm tall |
| 05 Inner box cap, PETG | charcoal | 0.6 g | 4 / 100% | no | |
| 06 Hang loop, PETG | black | 2.4 g | 4 / 100% | no | Keep it lying down, for strength |
| 07 Strap clip, PETG | black | 5.4 g | 3 / 15% | **yes** | Keep it lying down, or the spring tongue is weak |
| 08 Headphones, PLA | black | 14.8 g | 3 / 15% | no | Add a brim |
| 09 Speaker grille, PLA | black | 2.7 g | 3 / 15% | no | |
| 10 Ear badge, PLA | black | 2.3 g | 3 / 15% | no | |
| 11 Top hat, PLA | black | 5.0 g | 3 / 15% | **yes** | Add a brim |
| 12 Badge fig, PLA | lime | 0.2 g | 3 / 15% | no | |
| 13 Talk button, PLA | lime | 1.4 g | 3 / 15% | no | Add a brim |
| 14 Beanie, PLA | lime | 6.9 g | 3 / 15% | **yes** | Only a few |
| 15 Right foot, TPU | black | 2.8 g | 3 / 15% | no | Print TPU slowly |
| 16 Left foot, TPU | black | 3.1 g | 3 / 15% | no | |
| 17 Charging port cover, TPU | black | 0.3 g | 3 / 15% | no | |
| 18 Power switch cover, TPU | black | 0.7 g | 3 / 15% | no | |
| 19 Sprout, TPU | lime | 1.1 g | 3 / 20% | **yes** | Add a brim. Easier in PLA |
| 20 Front plate, acrylic | smoked | 2.5 g | | no | Use the DXF, or print the STL in dark see-through PETG |

In all: about 102 g of PETG, 34 g of PLA and 8 g of TPU, plus supports and brims.

**The hats, sprout and clip (07, 11, 14, 19) are optional.** Cube works without them. They are small parts, so keep them away from children under 3.

## If you don't have a material

- **PETG (01 to 05):** plain PETG is fine while Cube runs from USB only. Before adding batteries, print these five again in flame-retardant PETG (UL94 V-0).
- **No TPU:** print the feet in PETG and add stick-on rubber pads, and print the sprout in PLA. Hard plastic won't grip as a cover, so tape over the two openings instead.
- **No smoked acrylic:** a printed plate hides the picture unless the filament is see-through. Ask a laser-cutting shop for 1.2 mm smoked acrylic, and ask them to allow for the width of the cut.

## Also needed

- 4 screws, M2 x 10 mm, and 2 screws, M2 x 5 mm: pan head, cross recess, thread-forming for plastic
- 6 x 6 x 4.3 mm push switch on a small board, about 12 x 10.5 mm
- Foam pad 1 mm thick, 20 mm round, stuck to the speaker's magnet
- Soft foam pad 3 mm thick, behind the microphone, with a window cut for its metal can
- Glue that suits PETG, PLA, TPU and acrylic
- Small cross-head screwdriver, shaft at least 60 mm long and at most 4 mm thick
- Stranded silicone wire, 28 AWG, at most 1.2 mm thick over its cover, about 3 m in all
- Rosin-core solder, thin insulating tape, and a multimeter

## Wiring

Figgy's 3D design has every wire in its own colour (**Wire it**) and each step to solder and assemble (**Build it**). Match the name printed on your board, not its place in the picture.

| Wires | Cut length |
| --- | --- |
| 7 from the screen to the ESP32 | 130 mm |
| 5 from the microphone to the ESP32 | 150 mm |
| 5 from the amplifier to the ESP32 | 70 mm |
| 2 from the talk switch to the ESP32 | 120 mm |
| 2 from the amplifier to the speaker | 120 mm |
| Link from VCC to LED, on the screen, clear of the card socket | 35 mm |
| Link from L/R to GND, on the microphone | 20 mm |

## Putting it together

1. Solder everything on the bench first. Thread the switch's wires through the oval hole in the inner box before you solder them to the ESP32.
2. Test everything over USB while it lies on dry cardboard, with nothing bare touching.
3. Glue the face frame to the front shell. Line it up with two thin pins, about 1.5 mm, through the outer microphone holes. Keep glue out of the holes, and take the pins out afterwards.
4. From the open back, fit the microphone with its sound hole toward the three holes, then the talk button, then the hang loop.
5. Take any card out of the screen's socket. Tilt the screen about 30 degrees and put its speaker-side edge in first. Slide that edge under the two hooks as you lay it flat, then fit the two 5 mm screws. Its wired end goes on the side away from the speaker.
6. Put the speaker in, with its solder tabs toward the open back.
7. Slide in the wired inner box. Hold the button up, or turn Cube upside down, while you do. Fold the spare wire flat under the ESP32.
8. Test everything over USB again. Then fit the back with the four 10 mm screws.
9. Glue on the front plate, headphones, grille, badge and feet, and push in the two covers.

Have someone qualified check the design before you use it, above all before you add batteries.
