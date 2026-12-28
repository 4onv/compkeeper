# 403 Forbidden: you may need to accept its rules first

The kaggle CLI prints:

```
You don't have access to this resource.
If this is a competition, you may need to accept its rules first at
  https://www.kaggle.com/competitions/<competition>/rules
```

For a competition this almost always means you haven't joined it or haven't accepted its rules (some competitions
add rules later and ask again). Reading your submissions can also fail with `400 Bad Request` for the same reason.

## Fix

Open `https://www.kaggle.com/competitions/<competition>/rules` while logged in and click Join Competition (or I
Understand and Accept). There is no API for this step. Team members each need to accept.

With ck: `ck init` checks this before writing anything, and later errors come back as `auth.not_joined` with the
rules link. `ck doctor` shows it as a FAIL line with the same link. To try ck before joining anything, use
`ck init --demo`.
