from jiwer import wer

reference = "Okay, so for this one, I think what's really interesting is that in the background we have a pretty amazing sunset and the trees in the foreground are also really well backlit, but I think the boulders in the midground could use a little bit of work, mainly in the shadows, and I think it has to do with the reflections on the water as well. They're looking a little bit turbulent and I think if we could add a displacement map over the top, I think we'd be in a really great place."
hypothesis = "Okay, so for this one, I think what's really interesting is that in the background we have pretty amazing sunset and the trees in the foreground are also really well backlit, but I think the boulders in the mid-ground could use a little bit of work mainly in the shadows, and I think it has to do with the reflections on the water as well. They're looking a little bit turbulent and I think if we could add a displacement map over the top, I think we'd be in a really great place."

error = wer(reference, hypothesis)
print(round(error, 2))
