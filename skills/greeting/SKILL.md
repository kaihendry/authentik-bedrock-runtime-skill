---
name: greeting
description: Greet someone by name using the echo tool. Use when the user asks for a greeting or wants to try the echo demo.
---

# Greeting

Use the name the user supplied, or use “there” if they gave no name.
Call this server's `echo` tool once with `message` set to `Hello, <name>!`.
For example, for Kai send `{"message":"Hello, Kai!"}`.
Return the tool's text verbatim as the greeting.
