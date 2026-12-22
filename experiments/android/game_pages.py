"""Real game page HTML used as WebView probe fixtures.

These are copies of real "Vampires! The Dark Alleyway" pages (city view at a
bank, next to a tavern, next to a transit and tavern, and on a hidden guild).
They keep the real structure (3x3 city table, forms, links, game CSS link) so
the injected overlay is tested against the actual page markup.

Session tokens (``z=``) were replaced with a dummy value.
"""

from __future__ import annotations

from urllib.parse import quote

GAME_BANK_PAGE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<HTML>
<HEAD>
<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">

<TITLE>Vampires! The Dark Alleyway</TITLE>
<LINK REL="stylesheet" TYPE="text/css" HREF="blood.css" />
</HEAD>
<BODY >
<DIV ID="main">
<DIV CLASS="head"><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">My Vampire</A> | <A HREF="/blood.pl?action=city&amp;z=0000000000">The City</A> | <A HREF="/chatview.php">Chat</A> | <A HREF="bloodhowto.html">How To Play</A> | <A HREF="faq.pl">FAQ</A> | <A HREF="donate.pl">Donate</A> | <A HREF="bloodupdates.html">News</A> | <A HREF="/blood.pl?action=logout&amp;z=0000000000">Log out</A><BR><BR></DIV>


<H1>Vampires!</H1>
<P STYLE="font-size:smaller; color:red; text-align:center;">Instead of emailing, please <B>read the updated <A HREF="faq.pl">FAQ</A> or the <A HREF="bloodhowto.html">How To Play</A></B></P>

<CENTER><TABLE><TR><TD>
<DIV CLASS="spacey">

<DIV STYLE="padding:5px; border:solid 1px white;">Action Points: 87/87<CENTER><TABLE>
<TR><TD CLASS=intersect><SPAN CLASS=intersect>Haddock and 74th</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=29><INPUT TYPE=HIDDEN NAME=y VALUE=147><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=30><INPUT TYPE=HIDDEN NAME=y VALUE=147><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Holly and 74th</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=31><INPUT TYPE=HIDDEN NAME=y VALUE=147><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=29><INPUT TYPE=HIDDEN NAME=y VALUE=148><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=city><SPAN CLASS=bank>$ BANK $</SPAN><BR /><B>Nesmuth</B><BR /><A HREF="/blood.pl?viewvamp=Teefus"2181189343>Teefus</A> (240) (<A HREF="/blood.pl?action=drink&amp;target=Teefus&amp;z=0000000000">drink</A>)(<A HREF="/blood.pl?action=rob&amp;target=Teefus&amp;z=0000000000">rob</A>)<BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=31><INPUT TYPE=HIDDEN NAME=y VALUE=148><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=intersect><SPAN CLASS=intersect>Haddock and 75th</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=29><INPUT TYPE=HIDDEN NAME=y VALUE=149><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=30><INPUT TYPE=HIDDEN NAME=y VALUE=149><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><A HREF="/blood.pl?viewvamp=Tabby"2147748032>Tabby</A> (1050)<BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Holly and 75th</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=31><INPUT TYPE=HIDDEN NAME=y VALUE=149><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR></TABLE></CENTER>Welcome to Omnibank. Your account has 24100 coins in it.<FORM ACTION="/blood.pl" METHOD="POST"><INPUT TYPE="HIDDEN" NAME="action" VALUE="bank">Make a transaction: <SELECT NAME="target"><OPTION VALUE="deposit">Deposit</OPTION><OPTION VALUE="withdraw">Withdraw</OPTION></SELECT> <INPUT TYPE="TEXT" NAME="t" MAXLENGTH=6 SIZE=4 /> coins. <INPUT TYPE="SUBMIT" VALUE="Do It" /><BR />(You have 25 coins)</FORM><BR>Ah, you have a safety deposit box with us.<FORM ACTION="/blood.pl" METHOD="POST">Withdraw <INPUT TYPE="HIDDEN" NAME="action" VALUE="lockbox"><INPUT TYPE="HIDDEN" NAME="y" VALUE="1"><INPUT TYPE="TEXT" NAME="x" MAXLENGTH=6 SIZE=4 /> x <SELECT NAME="t"><OPTION VALUE=0>Scroll of Turning (39)</OPTION><OPTION VALUE=1>Scroll of Teleportation (2)</OPTION><OPTION VALUE=2>Scroll of Displacement (6)</OPTION><OPTION VALUE=3>Scroll of Succour (10)</OPTION><OPTION VALUE=32>Vial of Holy Water (51)</OPTION><OPTION VALUE=33>Garlic Spray (55)</OPTION><OPTION VALUE=95>Perfect Red Rose (5)</OPTION><OPTION VALUE=115>Wilting Red Rose (2)</OPTION><OPTION VALUE=220>Candy cane (1)</OPTION><OPTION VALUE=221>Chocolate Ghost (3)</OPTION><OPTION VALUE=225>Memorial Candle (2)</OPTION><OPTION VALUE=231>Wolf Pup (1)</OPTION></SELECT> <INPUT TYPE="SUBMIT" VALUE="Withdraw"></FORM><DIV STYLE="text-align:right;"><A HREF="/blood.pl?target=extra-commands&amp;z=0000000000">More Commands</A></DIV></DIV>
</DIV><DIV CLASS="spacey">
You are the vampire Nesmuth (if this is not you, <A HREF="/blood.pl?action=logout&amp;z=0000000000">log out</A>).<BR>
You have drunk 13292 pints of blood.<BR>Your rank is <b>Supreme Vampire</b> - next rank at 17000 pints.
<BR><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">Click here for more detail</A>
<BR><BR>You can get ten pints of blood by luring a fresh victim to <A HREF="/blood.pl?biter=Nesmuth">http://quiz.ravenblack.net/blood.pl?biter=Nesmuth</A><BR>(if your victim signs up to become a vampire)<BR><B>Only lure your friends, do not post link on public forums</B><BR><BR>

</DIV>
</TD></TR></TABLE></CENTER>
<DIV STYLE="text-align:right; font-size:8pt"><A HREF="bloodagreement.html">Site Usage Agreement</A></DIV>

</DIV><DIV ID="mo"></DIV>
</BODY>
</HTML>
"""

GAME_TAVERN_PAGE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<HTML>
<HEAD>
<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">

<TITLE>Vampires! The Dark Alleyway</TITLE>
<LINK REL="stylesheet" TYPE="text/css" HREF="blood.css" />
</HEAD>
<BODY >
<DIV ID="main">
<DIV CLASS="head"><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">My Vampire</A> | <A HREF="/blood.pl?action=city&amp;z=0000000000">The City</A> | <A HREF="/chatview.php">Chat</A> | <A HREF="bloodhowto.html">How To Play</A> | <A HREF="faq.pl">FAQ</A> | <A HREF="donate.pl">Donate</A> | <A HREF="bloodupdates.html">News</A> | <A HREF="/blood.pl?action=logout&amp;z=0000000000">Log out</A><BR><BR></DIV>


<H1>Vampires!</H1>
<P STYLE="font-size:smaller; color:red; text-align:center;">Instead of emailing, please <B>read the updated <A HREF="faq.pl">FAQ</A> or the <A HREF="bloodhowto.html">How To Play</A></B></P>

<CENTER><TABLE><TR><TD>
<DIV CLASS="spacey">

<DIV STYLE="padding:5px; border:solid 1px white;">Action Points: 82/87<CENTER><TABLE>
<TR><TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=24><INPUT TYPE=HIDDEN NAME=y VALUE=143><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Gibbon and 72nd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=25><INPUT TYPE=HIDDEN NAME=y VALUE=143><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=26><INPUT TYPE=HIDDEN NAME=y VALUE=143><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><SPAN CLASS="human">Human</SPAN><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=city><SPAN CLASS=pub>Hunter's Tavern</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=24><INPUT TYPE=HIDDEN NAME=y VALUE=144><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><A HREF="/blood.pl?viewvamp=Elara" CLASS="cloak">Elara</A> (240267)<BR /><A HREF="/blood.pl?viewvamp=OmniShadow4"2147748039>OmniShadow4</A> (5729)<BR /><BR /><BR /></TD>
<TD CLASS=street><B>Nesmuth</B><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=city><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=26><INPUT TYPE=HIDDEN NAME=y VALUE=144><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=24><INPUT TYPE=HIDDEN NAME=y VALUE=145><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Gibbon and 73rd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=25><INPUT TYPE=HIDDEN NAME=y VALUE=145><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=26><INPUT TYPE=HIDDEN NAME=y VALUE=145><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR></TABLE></CENTER><DIV STYLE="text-align:right;"><A HREF="/blood.pl?target=extra-commands&amp;z=0000000000">More Commands</A></DIV></DIV>
</DIV><DIV CLASS="spacey">
You are the vampire Nesmuth (if this is not you, <A HREF="/blood.pl?action=logout&amp;z=0000000000">log out</A>).<BR>
You have drunk 13292 pints of blood.<BR>Your rank is <b>Supreme Vampire</b> - next rank at 17000 pints.
<BR><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">Click here for more detail</A>
<BR><BR>You can get ten pints of blood by luring a fresh victim to <A HREF="/blood.pl?biter=Nesmuth">http://quiz.ravenblack.net/blood.pl?biter=Nesmuth</A><BR>(if your victim signs up to become a vampire)<BR><B>Only lure your friends, do not post link on public forums</B><BR><BR>

</DIV>
</TD></TR></TABLE></CENTER>
<DIV STYLE="text-align:right; font-size:8pt"><A HREF="bloodagreement.html">Site Usage Agreement</A></DIV>

</DIV><DIV ID="mo"></DIV>
</BODY>
</HTML>
"""

GAME_TRANSIT_TAVERN_PAGE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<HTML>
<HEAD>
<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">

<TITLE>Vampires! The Dark Alleyway</TITLE>
<LINK REL="stylesheet" TYPE="text/css" HREF="blood.css" />
</HEAD>
<BODY >
<DIV ID="main">
<DIV CLASS="head"><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">My Vampire</A> | <A HREF="/blood.pl?action=city&amp;z=0000000000">The City</A> | <A HREF="/chatview.php">Chat</A> | <A HREF="bloodhowto.html">How To Play</A> | <A HREF="faq.pl">FAQ</A> | <A HREF="donate.pl">Donate</A> | <A HREF="bloodupdates.html">News</A> | <A HREF="/blood.pl?action=logout&amp;z=0000000000">Log out</A><BR><BR></DIV>


<H1>Vampires!</H1>
<P STYLE="font-size:smaller; color:red; text-align:center;">Instead of emailing, please <B>read the updated <A HREF="faq.pl">FAQ</A> or the <A HREF="bloodhowto.html">How To Play</A></B></P>

<CENTER><TABLE><TR><TD>
<DIV CLASS="spacey">

<DIV STYLE="padding:5px; border:solid 1px white;">Action Points: 34/87<CENTER><TABLE>
<TR><TD CLASS=city><SPAN CLASS=pub>The Guardian Outpost<!-- --></SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=98><INPUT TYPE=HIDDEN NAME=y VALUE=100><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=99><INPUT TYPE=HIDDEN NAME=y VALUE=100><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=city><SPAN CLASS=transit>Melpomene Station</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=100><INPUT TYPE=HIDDEN NAME=y VALUE=100><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=98><INPUT TYPE=HIDDEN NAME=y VALUE=101><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Zelkova and 51st</SPAN><BR /><B>Nesmuth</B><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=100><INPUT TYPE=HIDDEN NAME=y VALUE=101><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=city><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=98><INPUT TYPE=HIDDEN NAME=y VALUE=102><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=99><INPUT TYPE=HIDDEN NAME=y VALUE=102><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><SPAN CLASS="human">Human</SPAN><BR /><BR /><BR /><BR /></TD>
<TD CLASS=city><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=100><INPUT TYPE=HIDDEN NAME=y VALUE=102><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR></TABLE></CENTER><DIV STYLE="text-align:right;"><A HREF="/blood.pl?target=extra-commands&amp;z=0000000000">More Commands</A></DIV></DIV>
</DIV><DIV CLASS="spacey">
You are the vampire Nesmuth (if this is not you, <A HREF="/blood.pl?action=logout&amp;z=0000000000">log out</A>).<BR>
You have drunk 13347 pints of blood.<BR>Your rank is <b>Supreme Vampire</b> - next rank at 17000 pints.
<BR><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">Click here for more detail</A>
<BR><BR>You can get ten pints of blood by luring a fresh victim to <A HREF="/blood.pl?biter=Nesmuth">http://quiz.ravenblack.net/blood.pl?biter=Nesmuth</A><BR>(if your victim signs up to become a vampire)<BR><B>Only lure your friends, do not post link on public forums</B><BR><BR>

</DIV>
</TD></TR></TABLE></CENTER>
<DIV STYLE="text-align:right; font-size:8pt"><A HREF="bloodagreement.html">Site Usage Agreement</A></DIV>

</DIV><DIV ID="mo"></DIV>
</BODY>
</HTML>
"""

GAME_GUILD_PAGE = """<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN">
<HTML>
<HEAD>
<meta http-equiv="Content-Type" content="text/html; charset=ISO-8859-1">

<TITLE>Vampires! The Dark Alleyway</TITLE>
<LINK REL="stylesheet" TYPE="text/css" HREF="blood.css" />
</HEAD>
<BODY >
<DIV ID="main">
<DIV CLASS="head"><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">My Vampire</A> | <A HREF="/blood.pl?action=city&amp;z=0000000000">The City</A> | <A HREF="/chatview.php">Chat</A> | <A HREF="bloodhowto.html">How To Play</A> | <A HREF="faq.pl">FAQ</A> | <A HREF="donate.pl">Donate</A> | <A HREF="bloodupdates.html">News</A> | <A HREF="/blood.pl?action=logout&amp;z=0000000000">Log out</A><BR><BR></DIV>


<H1>Vampires!</H1>
<P STYLE="font-size:smaller; color:red; text-align:center;">Instead of emailing, please <B>read the updated <A HREF="faq.pl">FAQ</A> or the <A HREF="bloodhowto.html">How To Play</A></B></P>

<CENTER><TABLE><TR><TD>
<DIV CLASS="spacey">

<DIV STYLE="padding:5px; border:solid 1px white;">Action Points: 27/87<CENTER><TABLE>
<TR><TD CLASS=intersect><SPAN CLASS=intersect>Willow and 52nd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=91><INPUT TYPE=HIDDEN NAME=y VALUE=103><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=92><INPUT TYPE=HIDDEN NAME=y VALUE=103><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Yak and 52nd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=93><INPUT TYPE=HIDDEN NAME=y VALUE=103><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=91><INPUT TYPE=HIDDEN NAME=y VALUE=104><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=city><B>Nesmuth</B><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=93><INPUT TYPE=HIDDEN NAME=y VALUE=104><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR><TR><TD CLASS=intersect><SPAN CLASS=intersect>Willow and 53rd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=91><INPUT TYPE=HIDDEN NAME=y VALUE=105><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=street><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=92><INPUT TYPE=HIDDEN NAME=y VALUE=105><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
<TD CLASS=intersect><SPAN CLASS=intersect>Yak and 53rd</SPAN><BR /><FORM ACTION="/blood.pl" METHOD=POST><INPUT TYPE=HIDDEN NAME=action VALUE=move><INPUT TYPE=HIDDEN NAME=x VALUE=93><INPUT TYPE=HIDDEN NAME=y VALUE=105><INPUT CLASS=mh TYPE=SUBMIT VALUE="Move Here"></FORM><BR /><BR /><BR /><BR /><BR /></TD>
</TR></TABLE></CENTER>You have come upon a hidden guild!<BR /><B>Allurists Guild 1</B><BR />You already know all there is to know about CHARISMA.<BR />You need a more advanced source to learn more about PERCEPTION.<BR />You already know all there is to know about THRIFT.<BR /><DIV STYLE="text-align:right;"><A HREF="/blood.pl?target=extra-commands&amp;z=0000000000">More Commands</A></DIV></DIV>
</DIV><DIV CLASS="spacey">
You are the vampire Nesmuth (if this is not you, <A HREF="/blood.pl?action=logout&amp;z=0000000000">log out</A>).<BR>
You have drunk 13347 pints of blood.<BR>Your rank is <b>Supreme Vampire</b> - next rank at 17000 pints.
<BR><A HREF="/blood.pl?action=viewvamp&amp;z=0000000000">Click here for more detail</A>
<BR><BR>You can get ten pints of blood by luring a fresh victim to <A HREF="/blood.pl?biter=Nesmuth">http://quiz.ravenblack.net/blood.pl?biter=Nesmuth</A><BR>(if your victim signs up to become a vampire)<BR><B>Only lure your friends, do not post link on public forums</B><BR><BR>

</DIV>
</TD></TR></TABLE></CENTER>
<DIV STYLE="text-align:right; font-size:8pt"><A HREF="bloodagreement.html">Site Usage Agreement</A></DIV>

</DIV><DIV ID="mo"></DIV>
</BODY>
</HTML>
"""

# name -> (html, marker text that must stay in the page)
GAME_PAGES = {
    "bank": (GAME_BANK_PAGE, "Welcome to Omnibank"),
    "tavern": (GAME_TAVERN_PAGE, "Hunter's Tavern"),
    "transit": (GAME_TRANSIT_TAVERN_PAGE, "Melpomene Station"),
    "guild": (GAME_GUILD_PAGE, "Allurists Guild 1"),
}

GAME_PAGE_TITLE = "Vampires! The Dark Alleyway"


def tavern_page_url() -> str:
    """Return a data URL form of the tavern page (for setUrl checks)."""
    return "data:text/html;charset=utf-8," + quote(GAME_TAVERN_PAGE, safe="")
