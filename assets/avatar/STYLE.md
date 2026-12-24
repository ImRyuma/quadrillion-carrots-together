# The farm animals: what they take from the game's look

Eight original models, made from scratch by `build_avatars.py` (shapes in `shapes.py`): cat, rabbit, wolf and lynx, each
in a male and a female version. Nothing of the game is copied, embedded or traced: its art (Steam screenshots, and its
meshes and materials opened read-only) was only looked at, to match the following.

| In the game | In the animals |
| --- | --- |
| Hand-painted, very saturated colours, warm light, blue-violet shadows; greens, earth browns, carrot orange | Each colour is a painted ramp from a hue-shifted shadow to a warm light; the shading (occlusion, height, light edges) picks the spot on it |
| Chunky, toy-like shapes with wide bevels; the dressed-up carrots wear oversized hats and scarves | Big round head (a third of the height), pot belly, thick cuffs, collars and hems, oversized hats |
| Matt materials (smoothness 0 to 0.6 on the props, 0 on creatures) | Smoothness 0.15, no normal map: the surface is painted |
| Carrot characters 700 to 2,000 triangles for 0.5 m, tools 250 to 7,500, the mandrake 23,700 | 20,500 to 26,100 triangles as designed, 29,900 in the heaviest clothes; the wolves of clay up to 70,000, much of it fur, hair and paws (they fill the screen in first person). `lighter.py` gets them there from nearly twice as many: model freely, then look at what it took away |
| Smooth shading with crisp creases, no outlines | Smooth, edges over 48 degrees kept sharp |

## In clay: the wolf and the she-wolf, and the others next

The first two in a new style: a cute chibi furry, clean and round. Head, snout and cheek fluff are one surface, and so are an
arm with its paw, a leg with its foot, the tail, an ear, a whole hairstyle, a boot. `clay.py` keeps such a piece as an exact
shape (soft volumes that melt into one another) and makes its mesh from that:

- few large locks with soft tips and soft furrows between them, no small ones; plain colours in large areas with clean edges;
- hair is one full volume with big locks combed over it from a whorl or a parting (`Hairdo`), each fullest before its middle and
  drawn out to a tip, a little darker in the furrows and lighter towards the tips. Each hairstyle is made again for under
  hats, cut to the room inside them, and a wreath is laid on each;
- big glossy eyes, each one lens with white, iris, pupil and lights drawn in its surface; a short snout, a small nose;
- no edge runs more than about a millimetre off the exact shape, and the light falls on it as on the exact shape, because each
  corner keeps the direction that one faces;
- a border between two colours is cut into the mesh along the exact line.

At most 70,000 triangles (checked). `lighter.py` leaves clay alone.

## In parts: cat, rabbit and lynx

Fur is small locks lying on the skin, combed away from the face, which stays clean. They borrow the normals of the skin
underneath, so they shade as one coat instead of as scales. Hair is thick smooth strands over a shell of the same colour.

## All of them

Every part is unrolled into one texture of 1024 x 1024 for its animal (arms and paws twice as finely as the rest). The file
holds no picture: each corner of the meshes says how light it is, which colour it has and what it is made of, and the mod
paints the texture from that (`src/qcmp/AvatarPaint.cs`), with strokes for fur and hair, a weave for linen, a twill for
denim, stitches for knitwear, blotches for leather... Changing a look repaints it, in about 10 ms.

The outfit's colour, by default the player's own (`PlayerColors.cs`), is always one large piece of clothing, and any hat
but the daisies. It is a different piece on each: dungarees, pinafore, waistcoat, dress, shirt, cape. Ears, muzzle and
tail tell the species apart from afar; the lynx by its black ear brushes, forked cheek ruff, spots, big paws and bobbed,
ink-dipped tail.

Players dress their animal (`src/qcmp/Look.cs`), each from its own lists: hair, coat, clothes, accessory, and the colours of
all these. A colour is a row of the palette the texture is painted from, so another colour is another row and the meshes stay. A coat's
pattern gives every place of the fur (ears, bands, paws, tail tip, patches on the back...) one of the coat's colours, and
adds its own patches to the face. Fur grows only where the chosen hair leaves it free.

Hats are made to measure for each of the eight heads. They hide the top of the hair, the cap also a short fringe and the
headscarf the nape, and wreaths and bands the curls they lie on; what still shows is pressed down to fit inside (`tuck_in`), and avatarcheck tries every hat on every hair.

Faces that nothing can see from outside are left out of the meshes, and a right limb is its left one mirrored.

All eight share their joints, height of the shoulders and paws, so every pose fits every pair. Poses can't bend a mesh:
each joint carries rigid pieces whose ends hide inside their neighbour, and crouching slides the legs up into the
clothes. The last step of every pose (`AvatarPose.KeepClear`) moves the arms out of the body, the head and the legs,
measured on what the animal wears; `avatarcheck --clip` then looks for what still sinks into something, for every
dressed animal in every animation. The eyes are three sets shown one at a time (open, shut with joy, shut with sorrow); the thumb only shows for a
thumbs up. The poses are in `src/qcmp/AvatarPose.cs`, which `harness/avatarcheck` checks and hands to `render_avatars.py`.
