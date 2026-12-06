"""Validated forms (continued from Activity 10, now with password confirmation)."""
from flask_wtf import FlaskForm
from wtforms import PasswordField, StringField, SubmitField
from wtforms.validators import Email, EqualTo, InputRequired, Length, ValidationError

from models import User


def strong_password(form, field):
    value = field.data or ""
    if not (any(c.isalpha() for c in value) and any(c.isdigit() for c in value)):
        raise ValidationError("Use at least one letter and one number.")


class RegisterForm(FlaskForm):
    email = StringField(
        "Email",
        description="Your school email address",
        validators=[InputRequired(message="Please enter your email."),
                    Email(message="That does not look like a valid email address."),
                    Length(max=120)],
    )
    password = PasswordField(
        "Password",
        validators=[InputRequired(message="Please choose a password."),
                    Length(min=8, message="Use at least 8 characters."),
                    strong_password],
    )
    confirm = PasswordField(
        "Confirm password",
        validators=[InputRequired(message="Please re-enter the password."),
                    EqualTo("password", message="The two passwords do not match.")],
    )
    submit = SubmitField("Create account")

    def validate_email(self, field):
        if User.query.filter_by(email=field.data.strip().lower()).first():
            raise ValidationError("That email is already registered. Please sign in instead.")


class LoginForm(FlaskForm):
    email = StringField("Email", validators=[InputRequired(message="Please enter your email."),
                                             Email(message="That does not look like a valid email address.")])
    password = PasswordField("Password", validators=[InputRequired(message="Please enter your password.")])
    submit = SubmitField("Sign in")
