// Offline motivational quotes. Short, widely documented attributions only.
export const QUOTES = [
  { text: "If you want to shine like a sun, first burn like a sun.", by: "A. P. J. Abdul Kalam" },
  { text: "Dream is not that which you see while sleeping, it is something that does not let you sleep.", by: "A. P. J. Abdul Kalam" },
  { text: "Arise, awake, and stop not till the goal is reached.", by: "Swami Vivekananda" },
  { text: "Take up one idea. Make that one idea your life.", by: "Swami Vivekananda" },
  { text: "You have a right to your actions, but never to the fruits of your actions.", by: "Bhagavad Gita 2.47" },
  { text: "The impediment to action advances action. What stands in the way becomes the way.", by: "Marcus Aurelius" },
  { text: "Waste no more time arguing what a good man should be. Be one.", by: "Marcus Aurelius" },
  { text: "Begin at once to live.", by: "Seneca" },
  { text: "Well done is better than well said.", by: "Benjamin Franklin" },
  { text: "Energy and persistence conquer all things.", by: "Benjamin Franklin" },
  { text: "Knowing is not enough; we must apply. Willing is not enough; we must do.", by: "Johann Wolfgang von Goethe" },
  { text: "We are what we repeatedly do. Excellence, then, is not an act, but a habit.", by: "Will Durant" },
  { text: "The best way to predict the future is to invent it.", by: "Alan Kay" },
  { text: "The only way to do great work is to love what you do.", by: "Steve Jobs" },
  { text: "Real artists ship.", by: "Steve Jobs" },
  { text: "Stay hungry. Stay foolish.", by: "Stewart Brand" },
  { text: "Done is better than perfect.", by: "Sheryl Sandberg" },
  { text: "You miss 100% of the shots you don't take.", by: "Wayne Gretzky" },
  { text: "Small deeds done are better than great deeds planned.", by: "Peter Marshall" },
  { text: "Success is the sum of small efforts, repeated day in and day out.", by: "Robert Collier" },
  { text: "Hard choices, easy life. Easy choices, hard life.", by: "Jerzy Gregorek" },
  { text: "Opportunities multiply as they are seized.", by: "Sun Tzu" },
  { text: "Make it work, make it right, make it fast.", by: "Kent Beck" },
  { text: "First, solve the problem. Then, write the code.", by: "John Johnson" },
  { text: "Nothing will work unless you do.", by: "Maya Angelou" },
  { text: "The best time to plant a tree was 20 years ago. The second best time is now.", by: "Proverb" },
  { text: "If you want to go fast, go alone. If you want to go far, go together.", by: "African proverb" },
  { text: "We do not inherit the earth from our ancestors; we borrow it from our children.", by: "Proverb" },
  { text: "The greatest threat to our planet is the belief that someone else will save it.", by: "Robert Swan" },
  { text: "What you do makes a difference, and you have to decide what kind of difference you want to make.", by: "Jane Goodall" },
];

/** A different quote each time, never repeating the last one shown on this device. */
export function nextQuote() {
  let last = -1;
  try { last = Number(localStorage.getItem("nexus.lastQuote") ?? -1); } catch { /* ignore */ }
  let i = Math.floor(Math.random() * QUOTES.length);
  if (i === last) i = (i + 1) % QUOTES.length;
  try { localStorage.setItem("nexus.lastQuote", String(i)); } catch { /* ignore */ }
  return QUOTES[i];
}
