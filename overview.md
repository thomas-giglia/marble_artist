# Final Project Overview

Your team will build two robots that work together to recreate a 3×3 image using colored marbles. A remote-controlled (RC) robot collects marbles and hands them to an automatic robot (autobot), which delivers marbles to target zones and then "draws" the image.

Teams have 5–6 members. The project runs in five stages, from reading the target image to photographing the finished drawing.

## Arena layout

The arena is 7 ft wide by 8 ft long. All zones are marked on the floor with masking tape, and every zone marked with a square is 1 ft × 1 ft.

!zones.png

| Zone | Location | Purpose |
| --- | --- | --- |
| Collection Zone | The open floor of the arena | Marbles are scattered here for the RC robot to collect |
| RC Bot Dock | Bottom-right corner | Starting position of the RC robot |
| Loading Dock | 4 ft from the top edge, 2 ft to the right of zone C | Starting position of the autobot; where the RC robot hands over marbles |
| Dropping Zone (A, B, C) | Three squares along the left edge, A at the top-left corner | The autobot drops one marble of the requested color in each |
| Drawing Corner | Top-right corner | The autobot places marbles here to draw the image |

## Stages

### Stage 0: Set the goal image

Milan will provide each team with a target image named goal.jpg. Save it in your team's folder. Your code reads the image, works out how many marbles of each color are needed to draw it, and sends this information to the autobot.

### Stage 1: Collect

Marbles of several colors are scattered across the Collection Zone. A team member drives the RC robot to pick them up. Collect enough marbles of the right colors for the whole run: at least 12 marbles, 9 for the 3×3 image and 3 for the Dropping Zone. Collecting a few extras of each color is recommended, since you will not know the Dropping Zone colors in advance.

### Stage 2: Load

The RC robot transfers its marbles to the autobot waiting at the Loading Dock. Once loaded, the autobot starts moving on its own. A button on the RC controller that sends a "go" signal to the autobot is allowed.

### Stage 3: Drop

The controller (Milan) broadcasts an MQTT message naming a marble color for each of zones A, B and C, for example:

```
{"A": "red", "B": "white", "C": "green"}
```

The autobot must drop exactly one marble of the requested color in each zone. You will receive the list of available colors and can calibrate your color sensor before the test.

### Stage 4: Draw

After its last drop, the autobot moves to the Drawing Corner and places its marbles to reproduce the goal image. It then returns to the Loading Dock and signals your camera to photograph the drawing. Save the photo as drawing.jpg and submit it as a deliverable.

## Rules and notes

- **Goal image.** The target image will be a 3×3 grid of colored squares similar to the sample image in the arena layout.
- **Floor.** All zones are flat, but the floor has a natural slope. Design with this in mind.
- **Markers.** You may place your own markers on the floor for navigation. Please make them removable so they do not confuse other teams.
- **Drawing platform.** You may build your own platform in the Drawing Corner to hold the marbles in place.
- **Reloading.** If the autobot runs short of marbles, it should return to the Loading Dock, where the RC robot can load more.
- **Camera.** You may mount your own overhead camera. Multiple computers may run at the same time, for example to track the robots.

## Grading

| Criterion |
| --- |
| The RC robot can be driven under control |
| The RC robot can pick up marbles |
| The autobot starts moving after receiving the marbles (a "go" button on the RC controller is allowed) |
| The autobot correctly reaches zones A, B and C  |
| Zones A, B and C each contain the correct marble |
| drawing.jpg matches goal.jpg (judged by visual inspection) |
| Notion documentation (see below) |
| **Total** |

## Notion documentation

Each student submits a Notion page with three parts.

1. **Project description.** This part can be shared by everyone in the group. Include:
    1. Final images (goal.jpg and drawing.jpg)
    2. CAD files
    3. Timeline
    4. A description of how the whole system works
    5. Task division: each member and what they did
2. **Your contribution.** What you personally worked on.
3. **Reflection.** A short note on what you learned and what you would do differently.
