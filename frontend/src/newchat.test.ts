import { expect, test } from 'vitest'
import { newChat } from './newchat'

test.each([
  'New chat', 'new conversation.', 'Open a new chat', 'Luna, open a new prompt', 'Open new prompt please',
  'Can you start a new conversation?', 'Could you please open up a fresh chat for me?', 'Start another chat now',
  'Open new chat for this Luna.', 'Start a new chat with you', 'Open a new chat in Personal AI please', 'New chat here',
])('"%s" opens an empty one', (text) => expect(newChat(text)).toBe(''))

test.each([
  ['Open a new chat and tell me a joke', 'tell me a joke'],
  ['New chat: what is 2 + 2?', 'what is 2 + 2?'],
  ['Start a new conversation. Read my notes.', 'Read my notes.'],
])('"%s" goes on in it', (text, rest) => expect(newChat(text)).toBe(rest))

test.each([
  'Open a new chat in Claude Code', 'What is a new chat?', "Don't open a new chat", 'Open a new tab',
  'Tell me about our new conversation', 'Start a new conversation with Priya on WhatsApp', 'Open the chat',
])('"%s" is something else', (text) => expect(newChat(text)).toBeNull())
