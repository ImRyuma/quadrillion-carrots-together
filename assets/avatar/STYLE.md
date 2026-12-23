# The farmer cat: what it takes from the game's look

Original model, made from scratch by `build_cat.py`. Nothing of the game is copied, embedded or traced: its art (Steam
screenshots, and its meshes and materials opened read-only) was only looked at, to match the following.

| In the game | In the cat |
| --- | --- |
| Hand-painted, very saturated colours, warm light, blue-violet shadows; greens, earth browns, carrot orange | Each colour is a painted ramp from a hue-shifted shadow to a warm light; the shading (occlusion, height, light edges) picks the spot on it |
| Chunky, toy-like shapes with wide bevels; the dressed-up carrots wear oversized hats and scarves | Big round head (a third of the height), pot belly, thick cuffs, collar and straps, wide straw hat |
| Matt materials (smoothness 0 to 0.6 on the props, 0 on creatures) | Smoothness 0.15, no normal map |
| Medium density: carrot characters 700 to 2,000 triangles for 0.5 m, tools 250 to 7,500, the mandrake 23,700 | 8,218 triangles for 1.63 m |
| Smooth shading with crisp creases, no outlines | Smooth, edges over 48 degrees kept sharp |

Choices: cream fur with cinnamon markings and a sailor shirt stand out against grass, soil and all eight player
colours. The dungarees, neckerchief and hat band take the player's colour (`PlayerColors.cs`), so it reads from every
side and from afar. The player's capsule and camera (1.7 m) are higher than the cat; held tools hang on its paw
(`Grip`), not on the camera, so they don't float.

Poses can't bend a mesh, so each pivot carries one rigid piece whose end hides inside its neighbour: crouching slides
the legs up into the belly.
