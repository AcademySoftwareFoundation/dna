// The review transcripts from evals/20260620/dataset/transcripts (TST_010_0010-0040
// edited to match their stills from Charge), streamed
// by the in-review demo's transcript feed. Cycled in this order, one per
// version that's set in review.

export interface TranscriptLine {
  speaker: string;
  text: string;
}

export interface Transcript {
  shot: string;
  lines: TranscriptLine[];
}

export const TRANSCRIPTS: Transcript[] = [
  {
    shot: 'TST_010_0010',
    lines: [
      {
        speaker: 'Dennis',
        text: 'Hi, how are we? Good morning.',
      },
      {
        speaker: 'Ken',
        text: 'Morning, good night, who knows!',
      },
      {
        speaker: 'Phil',
        text: 'Haha.',
      },
      {
        speaker: 'John',
        text: 'Let\'s get into it.',
      },
      {
        speaker: 'Dennis',
        text: 'Okay, well to start, this is looking a little dark. I like how far the robot has come along, the face detail is looking really good, but let\'s go ahead and lift the whole thing a stop and bring in a bit more detail in the shadows. That would be good.',
      },
      {
        speaker: 'Ken',
        text: 'Ok, sounds good Dennis, is there anything you\'d like us to do with the chest light? Keep the bloom? Nix it?',
      },
      {
        speaker: 'John',
        text: 'For the record, we\'re not married to it.',
      },
      {
        speaker: 'Dennis',
        text: 'Nope yeah, I think we can tighten it up. It\'s drawing the eye and I\'m really trying to focus on the robot\'s face here.',
      },
      {
        speaker: 'Phil',
        text: 'Chair good? Happy with the set dressing?',
      },
      {
        speaker: 'Dennis',
        text: 'Yep, all good there. That\'s about all I had.',
      },
      {
        speaker: 'John',
        text: 'Nice, we\'ll take a look.',
      },
      {
        speaker: 'Ken',
        text: 'Yep thanks, let\'s move on.',
      },
      {
        speaker: 'Dennis',
        text: 'Oh wait, sorry, let\'s also just get a little bit of warm practical light coming in from screen right. Would like a little more flicker on his face there.',
      },
      {
        speaker: 'Ken',
        text: 'Yep.',
      },
      {
        speaker: 'Dennis',
        text: 'Something to show there\'s a fire in the room, give his face something to catch.',
      },
      {
        speaker: 'Ken',
        text: 'Yep, yep, okay we\'ll take a look.',
      },
      {
        speaker: 'Phil',
        text: 'alright, next one.',
      },
    ],
  },
  {
    shot: 'TST_010_0020',
    lines: [
      {
        speaker: 'Ken',
        text: 'This one\'s still a bit of a WIP.',
      },
      {
        speaker: 'Phil',
        text: 'Yeah, Dennis, John\'s done a great job here, but we wanted to get this over so you could take a look before we went any further with it.',
      },
      {
        speaker: 'John',
        text: 'It\'s a bit more than a first pass, but we wanted to gauge feelings about how much of the room we see around the candles.',
      },
      {
        speaker: 'Dennis',
        text: 'Yeah, reading the submission notes here, I think we\'re looking good. We want to read the candles and the shelves, so we know there\'s stuff around him, but want to hold onto that cave feeling. Don\'t want to see the back wall at all.',
      },
      {
        speaker: 'Ken',
        text: 'Right right.',
      },
      {
        speaker: 'Dennis',
        text: 'I think you\'re on the right track, I had some other things I wanted to address though. The way he\'s handling the rifle is looking a little stiff. If we can get just a little bit of movement. Let\'s have him shift his weight as he lifts it.',
      },
      {
        speaker: 'Phil',
        text: 'Ah, okay, that\'s going to involve some more animation.',
      },
      {
        speaker: 'Ken',
        text: 'Not a problem, Dennis, makes sense.',
      },
      {
        speaker: 'Dennis',
        text: 'Also, I think we can lose the spec on his jacket. Should read as old worn leather, not like it\'s wet.',
      },
      {
        speaker: 'Ken',
        text: 'You got it, thanks we\'re on it.',
      },
    ],
  },
  {
    shot: 'TST_010_0030',
    lines: [
      {
        speaker: 'Dennis',
        text: 'Okay so here, we need to kill this post in the foreground. That\'s bumping with the structure.',
      },
      {
        speaker: 'Ken',
        text: 'Don\'t want to see it?',
      },
      {
        speaker: 'Dennis',
        text: 'No that\'s gotta go, need to be able to read the window lights.',
      },
      {
        speaker: 'Ken',
        text: 'You got it.',
      },
      {
        speaker: 'Dennis',
        text: 'We\'re also going to want to lose the haze a bit, they like the mood of it, but the structure is getting lost back there.',
      },
      {
        speaker: 'Ken',
        text: 'Okay. How are we feeling about the mountains in the back there?',
      },
      {
        speaker: 'Dennis',
        text: 'Fine, it\'s really just the foreground post, and wanting to read what\'s going on on the structure.',
      },
      {
        speaker: 'Phil',
        text: 'This hut here on the left, I know we had a few conversations about the roof. Are we happy with what we\'re looking at now?',
      },
      {
        speaker: 'Dennis',
        text: 'Yeah, that\'s looking a lot better, thanks again for taking another pass at that.',
      },
      {
        speaker: 'Ken',
        text: 'Yup. Alright, all good here?',
      },
      {
        speaker: 'Dennis',
        text: 'Yep.',
      },
    ],
  },
  {
    shot: 'TST_010_0040',
    lines: [
      {
        speaker: 'Ken',
        text: 'Hangar lighting...',
      },
      {
        speaker: 'Dennis',
        text: 'Yep, that\'s looking fine, they want to push in now down the walkway.',
      },
      {
        speaker: 'Ken',
        text: 'Okay.',
      },
      {
        speaker: 'Dennis',
        text: 'Not immediately, so, um, hold on the wide for a beat, and then a slow push that ends on the rack at the far end.',
      },
      {
        speaker: 'Ken',
        text: 'Yep, I see, okay.',
      },
      {
        speaker: 'Phil',
        text: 'Dennis, are we liking the floor? We had talked about the grime.',
      },
      {
        speaker: 'Dennis',
        text: 'Yep, floor looking much better, like the scuffs here. Let\'s do the push, and bring the overhead lights down half a stop, and we should be able to put this one to bed.',
      },
      {
        speaker: 'Ken',
        text: 'Great.',
      },
      {
        speaker: 'Phil',
        text: 'Thanks Dennis.',
      },
      {
        speaker: 'John',
        text: 'Dennis, just briefly, on the push there, are we thinking a quick move? What are we looking for there?',
      },
      {
        speaker: 'Dennis',
        text: 'No, slow, the whole length of the shot I\'ve been told, they are looking for it to creep in, it\'s a bit long, but it\'s what they\'re looking for.',
      },
      {
        speaker: 'John',
        text: 'Okay, yep.',
      },
      {
        speaker: 'Ken',
        text: 'Yep, great',
      },
      {
        speaker: 'Phil',
        text: 'Thanks, it\'s been a fun one Dennis.',
      },
      {
        speaker: 'Dennis',
        text: 'I\'m glad.',
      },
    ],
  },
  {
    shot: 'TST_020_0010',
    lines: [
      {
        speaker: 'Ken',
        text: 'Bulb glow...',
      },
      {
        speaker: 'Dennis',
        text: 'Yep, much better.',
      },
      {
        speaker: 'Ken',
        text: 'Happy with the movement?',
      },
      {
        speaker: 'Dennis',
        text: 'Yes, we can push this through, call it good to go.',
      },
      {
        speaker: 'Ken',
        text: 'Alright, great news. We\'ll push it through to tech check.',
      },
    ],
  },
  {
    shot: 'TST_020_0020',
    lines: [
      {
        speaker: 'Dennis',
        text: 'Okay, on this one we\'re going to need a lot more detail on the desert. I know the suns getting low, but if we can get some more contrast in there, I think we\'d see things a lot better. Should read the dunes more, and get the sense of depth. Whole thing is looking kind of one dimensional.',
      },
      {
        speaker: 'Ken',
        text: 'Yep, alright. Sun set feeling good? Colors?',
      },
      {
        speaker: 'Dennis',
        text: 'Yes, looking great, I think we should dial back our haze though, this isn\'t cutting right with the surrounding shots. Needs to look a bit more beautiful here, less apocalyptic.',
      },
      {
        speaker: 'Ken',
        text: 'Alright, sounds good, we\'ll take a look.',
      },
    ],
  },
  {
    shot: 'TST_020_0030',
    lines: [
      {
        speaker: 'Ken',
        text: 'Smoke plumes...',
      },
      {
        speaker: 'Dennis',
        text: 'They like this. Really looking a lot better. I told them we weren\'t sure if it was too much on the smoke, but they said they loved it so we\'re looking good there.',
      },
      {
        speaker: 'Ken',
        text: 'Great, that\'s awesome to hear.',
      },
      {
        speaker: 'Dennis',
        text: 'Small thing here, they do want to nudge the cruiser on the right there over with the smaller ships as well. Basically want to bright in left so we can see the whole cruiser.',
      },
      {
        speaker: 'Ken',
        text: 'Ah, missing the rest of it there, I see.',
      },
      {
        speaker: 'Phil',
        text: 'Yep, makes sense, we can take a pass at that.',
      },
      {
        speaker: 'Dennis',
        text: 'Thanks, I think that should get us the rest of the way on this one.',
      },
      {
        speaker: 'Ken',
        text: 'Brilliant, thanks, yeah this one we were happy to work on Dennis, glad this is getting closer.',
      },
      {
        speaker: 'Dennis',
        text: 'Alright, yeah happy to see it.',
      },
      {
        speaker: 'Ken',
        text: 'Nice, um, so...',
      },
      {
        speaker: 'Phil',
        text: 'Think that\'s all she wrote guys...',
      },
      {
        speaker: 'John',
        text: 'Alright! Anything else here Dennis?',
      },
      {
        speaker: 'Dennis',
        text: 'That\'s it? Wow we\'re getting closer here. Nope, happy to see things coming along.',
      },
      {
        speaker: 'Ken',
        text: 'Alrighty, talk soon, we\'ll be in touch.',
      },
      {
        speaker: 'Dennis',
        text: 'yep, thanks everyone.',
      },
      {
        speaker: 'John',
        text: 'Bye.',
      },
      {
        speaker: 'Dennis',
        text: 'See ya.',
      },
      {
        speaker: 'Ken',
        text: 'Bye.',
      },
    ],
  },
];
