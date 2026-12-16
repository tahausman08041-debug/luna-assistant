"""Jokes and facts the desk pet tells without the AI. It doesn't repeat one until it has told them all."""
import os
import json
import random
import re

JOKES = """Why don't robots ever panic? They have nerves of steel.
Why did the computer go to the doctor? It caught a virus.
What's a robot's favourite snack? Computer chips.
Why was the robot so tired? It had a hard drive home.
Why did the LED break up with the resistor? It couldn't handle the resistance.
What do you call a fake noodle? An impasta.
Why did the scarecrow win an award? He was outstanding in his field.
Why can't you trust an atom? They make up everything.
Why did the bicycle fall over? It was two tired.
What do you call cheese that isn't yours? Nacho cheese.
Why did the student eat his homework? The teacher said it was a piece of cake.
Why was the maths book sad? It had too many problems.
What did the ocean say to the beach? Nothing, it just waved.
Why don't eggs tell jokes? They'd crack each other up.
What do you call a sleeping dinosaur? A dino snore.
How does a penguin build its house? Igloos it together.
Why did the WiFi and the computer get along? They had a connection.
What do you get if you cross a cat with a dark horse? Kitty Perry. Okay, that one was bad.
Why was six afraid of seven? Because seven eight nine.
Why did the phone wear glasses? It lost its contacts.
What's orange and sounds like a parrot? A carrot.
Why did the programmer quit his job? He didn't get arrays.
There are ten kinds of people. Those who understand binary, and those who don't.
I told my battery a joke. It got a real charge out of it.
Why are ghosts bad liars? You can see right through them.""".split("\n")

FACTS = """Octopuses have three hearts and blue blood.
Bananas are berries, but strawberries aren't.
Honey never really spoils if it's sealed. People found old honey in ancient tombs.
A day on Venus is longer than a year on Venus.
Sharks have been around longer than trees.
K2 in Pakistan is the second highest mountain in the world.
Wombats make poop shaped like cubes.
Your phone has more computing power than the computers that landed people on the Moon.
Sea otters hold hands while they sleep, so they don't drift apart.
The Karakoram Highway is one of the highest paved roads in the world.
A bolt of lightning is hotter than the surface of the Sun.
Butterflies can taste with their feet.
The Indus Valley city of Mohenjo-daro had drains and toilets over four thousand years ago.
There are more possible chess games than atoms in the part of the universe we can see.
Cows have best friends and get stressed when they're apart.
The Eiffel Tower grows a little taller in summer, because hot metal expands.
Hot water can sometimes freeze faster than cold water.
A group of flamingos is called a flamboyance.
The shortest war in history lasted less than an hour.
Crows can remember human faces for years.""".split("\n")

left = {"joke": [], "fact": []}


MORE_FACTS = """A day on Venus is longer than its year.
Your heart beats about a hundred thousand times a day.
Light from the Sun takes about eight minutes to reach you.
Sharks have been around longer than trees.
A bolt of lightning is about five times hotter than the surface of the Sun.
Water can boil and freeze at the same time, at a special pressure called the triple point.
Neutron stars are so dense that a teaspoon of one would weigh billions of tons.
Sound travels about four times faster in water than in air.
The Karakoram Highway is one of the highest paved roads in the world.
K2 is the second highest mountain on Earth, and many climbers find it harder than Everest.
Pakistan has one of the largest canal irrigation systems in the world.
An octopus has blue blood and nine brains, sort of. Each arm has its own cluster of nerves.
Your bones are constantly being rebuilt. Most of your skeleton is replaced about every ten years.
There are more possible chess games than atoms in the observable universe.
The first computer bug was a real moth, found inside a computer in 1947.
Cows have best friends, and they get stressed when they're apart.
Wombat droppings are shaped like cubes.
The Moon is drifting away from Earth by almost four centimetres every year.
Your stomach makes a new lining every few days, so that it doesn't digest itself.
Hot water can sometimes freeze faster than cold water, and scientists still argue about why.
A group of flamingos is called a flamboyance.
Glass is made mostly from sand.
The ancient city of Mohenjo Daro had drains and bathrooms over four thousand years ago.
Copper kills many bacteria that land on it, within hours.
Jupiter is so big that all the other planets could fit inside it.""".split("\n")
FACTS = list(FACTS) + MORE_FACTS
try:  # official_joke_api (MIT), filtered
    with open(os.path.expanduser("~/lists/jokes_ok.json"), encoding="utf-8") as f_:
        JOKES = list(JOKES) + [j for j in (x.replace(" | ", " ") for x in json.load(f_)) if not re.search(r"knock|boogie|dam\.$", j, re.I)]
except (OSError, ValueError) as e_:
    print("[JOKES]", e_, flush=True)


def pick(kind, everything):
    if not left[kind]:
        left[kind] = random.sample(everything, len(everything))
    return left[kind].pop()


def handle(message):
    low = message.lower()
    if len(low.split()) > 9 or re.search(r"\babout\b|\bwhy\b|\bin fact\b", low):
        return None
    if re.search(r"\bjokes?\b|\bmake me laugh\b", low) or (re.fullmatch(r"\W*(another|one more)( one)?\W*", low) and handle.last == "joke"):
        handle.last = "joke"
        return pick("joke", JOKES)
    if re.search(r"\b(fun |random |cool )?facts?\b", low) or (re.fullmatch(r"\W*(another|one more)( one)?\W*", low) and handle.last == "fact"):
        handle.last = "fact"
        return pick("fact", FACTS)
    return None


handle.last = None
