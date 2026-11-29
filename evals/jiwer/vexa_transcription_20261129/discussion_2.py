from jiwer import wer

reference = "I think the tree on the right is looking really good. The background mountains are absolutely beautiful. The sunset color is really well done, and I think overall the boulders in the middle of the foreground are looking really good as well. I think that there could be some more shading in the middle of those more round boulders, but I think overall the general design of the landscape is really trending in a positive direction."
hypothesis = "I think the tree on the right is looking really good. The background mountains are absolutely beautiful. The sunset color is really well done. And I think overall the boulders in the middle of the foreground are looking really good as well. I think that there could be some more shading. There could be some more shading in the middle of those more round boulders. But I think overall the general design... ...of the landscape is really trending in a positive direction."

error = wer(reference, hypothesis)
print(round(error, 2))
