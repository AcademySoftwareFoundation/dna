from jiwer import wer

reference = "OK, so for this guy, I think the overall look is really positive. I think it's heading in the right direction. I think the fire in the middle could probably go, so we could get rid of that tree in the middle as well. In the background, I think there's a lot of good stuff in terms of detailing, and I think we can add a little bit of highlights to the midground to really help those people in the middle pop."
hypothesis = "OK, so for this guy, I think the overall look is really positive. I think it's heading in the right direction. I think the fire in the middle could probably go, so we could get rid of that tree in the middle. In the background, I think there's a lot of good stuff in terms of detailing, and I think we can add a little bit of highlight. A little bit of highlights to the mid-ground to really help those people."

error = wer(reference, hypothesis)
print(round(error, 2))
