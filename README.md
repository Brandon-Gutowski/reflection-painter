# Reflection Painter

A Blender extension for product lighting. Click a spot on a bottle, can or other glossy product and Reflection Painter drops an area light card where that highlight will show up from the scene camera. Then slide it, and change its width, softness and distance. The card is a real light, so it shows in reflections and lights the product too.

- Blender 4.2 or newer (tested on 4.2.23 LTS and 5.2.2)
- **Cycles only**
- Version 1.0.0

## Install

1. Download `reflection_painter-1.0.0.zip`. Don't unzip it.
2. In Blender, open **Edit > Preferences > Get Extensions**, click the **v** menu in the top right and choose **Install from Disk...**. Pick the zip. (You can also drag the zip into the Blender window.)
3. Make sure **Reflection Painter** is ticked under **Add-ons**.
4. In the 3D Viewport press **N** to open the sidebar and click the **Reflection Painter** tab.

To remove it, go to **Edit > Preferences > Add-ons**, open **Reflection Painter**, and use **Uninstall** in its **v** menu. Cards you already placed stay in your .blend files as ordinary area lights.

## Placing a card

1. Make sure the scene has an active camera. Without one the panel says *No active camera. Add one: highlights are placed for it.*
2. Pick a **Card Shape**: **Strip**, **Square**, **Round** or **Gradient**. Strip is the default, a tall thin strip that suits a can or bottle edge. Gradient is a strip that fades from bright to dark along its length.
3. Click **Paint Highlight**, then click the product where you want the highlight. Placement uses the scene camera, so it doesn't matter which angle you're looking from in the viewport.

## Controls

While you're painting:

| Input | What it does |
| --- | --- |
| Click on the product | Place the highlight there |
| Drag | Slide the highlight along the surface. The card follows |
| Wheel | Card distance |
| Shift+Wheel | Card width |
| Ctrl+Wheel | Zoom the view |
| Shift+Click | Add another card |
| Enter, Space or Right-click | Done |
| Esc | Cancel. Removes the cards placed in that session, or puts an edited card back |

A key hint shows in the bottom left of the viewport unless you turn off **Show Viewport Hint**. Ctrl+Z undoes a whole painting session in one step.

## Cards

Cards go into a **Reflection Painter Cards** collection. They're hidden from the camera, so you only see them in reflections and in the light they cast. Each one shows up in the **Cards** list:

- The eye hides or shows a card.
- The button beside the list solos the selected card. Click it again to show them all.
- The **X** deletes the selected card.
- Click a card in the list to select it. Double-click its name to rename it.

**Re-aim All to Camera** re-aims every card after you move the camera or the product.

Select a card to get its own controls: **Shape**, **Width**, **Length** (strips only), **Softness**, **Power**, **Tint** and **Distance**. A Gradient card also gets a **Gradient (along the length)** ramp you can edit. **Slide Highlight** lets you drag that card's highlight to a new spot.

## Settings

The **Settings** sub-panel (also under **Edit > Preferences > Add-ons > Reflection Painter**) sets the defaults for new cards: **Card Distance** (1.50, as a multiple of the product's size), **Card Size** (1.00), **Card Brightness** (10.00), **Align to Long Axis** (on, so strips run up a standing bottle) and **Show Viewport Hint** (on). They're saved with your Blender preferences.

## Things to know

- **Cycles only.** The placement maths matches how Cycles reflects area lights. In another engine the top of the panel says *Reflection Painter is built for Cycles. Other engines won't match.* with a **Use Cycles** button.
- **Units.** Card sizes, distances and brightness follow the product's size, so a card looks the same in metre, centimetre and millimetre scenes. The **Power** number itself reads higher in cm and mm scenes. That's expected: Cycles doesn't apply the unit scale to lights, so the same card needs more watts when the scene is modelled in smaller units.
- **Blender 4.2 and sharp edges.** If your product has flat faces next to smooth ones, like the rim of a can, mark those edges sharp (Shade Auto Smooth or Smooth by Angle). Otherwise in 4.2 a highlight near them can land slightly off the click. Blender 5.x doesn't have this problem.
- **Marks Toolkit.** You can have this and Marks Toolkit 1.2 installed at the same time. They use separate names and separate card collections, so they don't clash. Cards placed by one show up only in that one's list.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
