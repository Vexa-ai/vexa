- **Two requests for the same bot at the same moment start one bot.** Two creates of one workload at once could
  both start a bot. The second now waits for the first and gets the same bot. The runtime's start metric counts
  such a repeated create under the new outcome `touched` instead of `started`.
