# The farm animals: what they take from the game's look

Eight original models, made from scratch by `build_avatars.py` (shapes in `shapes.py` and `clay.py`): cat, rabbit, wolf and lynx, each
in a male and a female version. Nothing of the game is copied, embedded or traced: its art (Steam screenshots, and its
meshes and materials opened read-only) was only looked at, to match the following.

| In the game | In the animals |
| --- | --- |
| Hand-painted, very saturated colours, warm light, blue-violet shadows; greens, earth browns, carrot orange | Each colour is a painted ramp from a hue-shifted shadow to a warm light; the shading (occlusion, height, light edges) picks the spot on it |
| Chunky, toy-like shapes with wide bevels; the dressed-up carrots wear oversized hats and scarves | Big round head (a third of the height), pot belly, thick cuffs, collars and hems, oversized hats |
| Matt materials (smoothness 0 to 0.6 on the props, 0 on creatures) | Smoothness 0.15, no normal map: the surface is painted |
| Carrot characters 700 to 2,000 triangles for 0.5 m, tools 250 to 7,500, the mandrake 23,700 | 43,000 to 56,000 triangles as designed, 66,400 in the heaviest look, much of it fur, hair and paws (they fill the screen in first person) |
| Smooth shading with crisp creases, no outlines | Smooth, edges over 48 degrees kept sharp |

## In clay

A cute chibi furry, clean and round. Head, snout and cheeks are one surface, and so are an arm with its paw, a leg with its
foot, the tail, an ear, a whole hairstyle, a boot. `clay.py` keeps such a piece as an exact shape (soft volumes that melt
into one another) and makes its mesh from that:

- few large locks with soft tips and soft furrows between them, no small ones; plain colours in large areas with clean edges;
- hair is one full volume with big locks combed over it from a whorl or a parting (`Hairdo`), side by side in one layer, never
  one over another; each is fullest before its middle and drawn out to a tip, a little darker in the furrows and lighter
  towards the tips. Each hairstyle is made again for under hats, pressed down to the room inside them, and a wreath, a mouse
  or a carrot is laid on each;
- big glossy eyes, each one lens with white, iris, pupil and lights drawn in its surface; a short snout, a small nose
  (`FACES` has what tells one species' face from another's);
- no edge runs more than about a millimetre off the exact shape, and the light falls on it as on the exact shape, because each
  corner keeps the direction that one faces;
- a border between two colours is cut into the mesh along the exact line, and a coat's patches are thin sheets of colour lying
  on the fur, cut the same way.

At most 70,000 triangles (checked). `lighter.py` thins out the cloth and leaves clay alone. `packer.py` packs
the meshes for the mod, to about a fifth; both sides must change together (`AvatarUnpacker` in AvatarData.cs).

## The rest

Every part is unrolled into one texture of 1024 x 1024 for its animal (arms and paws twice as finely as the rest). The file
holds no picture: each corner of the meshes says how light it is, which colour it has and what it is made of, and the mod
paints the texture from that (`src/qcmp/AvatarPaint.cs`), with strokes for fur and hair, a weave for linen, a twill for
denim, stitches for knitwear, blotches for leather... Changing a look repaints it, in about 10 ms.

The outfit's colour, by default the player's own (`PlayerColors.cs`), is always one large piece of clothing, and any hat
but the daisies. It is a different piece on each: dungarees, pinafore, waistcoat, dress, shirt, cape. Ears, muzzle and
tail tell the species apart from afar: the rabbits' long ears (one of the doe's has flopped) and pompom, the cats' whiskers and
striped tail, the lynxes' black ear brushes, forked cheek ruff, spots, big paws and bobbed, ink-dipped tail.

Players dress their animal (`src/qcmp/Look.cs`), each from its own lists: hair, coat, clothes, accessory, and the colours of
all these. A colour is a row of the palette the texture is painted from, so another colour is another row and the meshes stay. A coat's
pattern gives every place of the fur (ears, bands, paws, tail tip, patches on the back...) one of the coat's colours, and
adds its own patches to the face.

Hats are made to measure for each of the eight heads. The hair under them is pressed down to fit inside (`Hairdo.under_hats`), and
comes out from under the brim in whole locks; wreaths, bands, the mouse and the carrot are laid on each hairstyle, and avatarcheck tries every hat on every hair.

Faces that nothing can see from outside are left out of the meshes, and a right limb is its left one mirrored.

All eight share their joints, height of the shoulders and paws, so every pose fits every pair. Poses can't bend a mesh:
each joint carries rigid pieces whose ends hide inside their neighbour. The knees are the exception: `AvatarLeg` bends
the leg meshes in the game (the sheets made with Blender still show them straight), so legs and trousers need a few
rings of points around the knee. The last step of every pose (`AvatarPose.KeepClear`) puts the soles on the ground,
then moves the arms out of the body, the head and the legs, measured on what the animal wears; before it, `AvatarSway` adds the sway of ears and tail; `avatarcheck --clip` then looks for what still sinks into something, for every
dressed animal in every animation. The eyes are three sets shown one at a time (open, shut with joy, shut with sorrow). The thumb is
made sticking out and folded over the fingers by `Thumb.fold`; the file holds both, and `AvatarArm.Bend` goes from one to the other for a
thumbs up (the sheets made with Blender show it folded). The poses are in `src/qcmp/AvatarPose.cs`, which `harness/avatarcheck` checks and hands to `render_avatars.py`.
